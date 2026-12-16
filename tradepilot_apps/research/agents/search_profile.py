"""Profile facts from ONE cited search, for what a company's own website did not say.

A website that is built with JavaScript, or just short, leaves business type, products, business model and own brand empty. Each of
the COMPANY, BUSINESS_MODEL and PRODUCT steps then asks one plain question ("What does X make or sell?") and keeps a line only when
Google ties it to a cited page and the value looks like what its label says. The claim's source is that cited page, so it stays
UNVERIFIED, and a fact the site already gave in this run is never replaced. The question is asked when at least one of the step's
fields is still empty after the site was read (owner request: find as many details as possible; the cost is the search)."""

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit

from tradepilot_apps.common.models import SourceType
from tradepilot_apps.common.normalizers import normalize_domain, normalize_name
from tradepilot_apps.dictionary.models import DataType, FieldDefinition
from tradepilot_apps.evidence.models import EvidenceClaim
from tradepilot_apps.research.agents.common import ClaimWriter, filled_keys, open_gap
from tradepilot_apps.research.agents.headquarters import NOT_ANSWERS, source_type_for
from tradepilot_apps.research.agents.quality import is_bare_answer, is_call_to_action, is_user_generated, split_items
from tradepilot_apps.research.models import GapReason
from tradepilot_apps.research.providers.base import Citation, GroundedAnswer
from tradepilot_apps.research.providers.public_facts import PublicCompanyFacts, public_facts
from tradepilot_apps.research.services.handlers import GroundedBudgetExhausted, StepContext

logger = logging.getLogger(__name__)

MAX_MANY = 10
# "Not publicly disclosed (small maker)" says nothing about the company: never a value.
NO_INFORMATION = re.compile(r"^not (disclosed|specified|available|listed|known|applicable)\b|\bnot publicly\b", re.I)


@dataclass(frozen=True)
class Slot:
    label: str  # the bullet label the question asks for, lower case
    key: str  # the dictionary field it fills
    max_words: int = 12
    many: bool = False  # several bullets (or a comma list) with this label, one claim each
    url: bool = False  # the value is an address on the company's own site
    hosts: tuple[str, ...] = ()  # with `url`: an address on one of these sites instead (for example a LinkedIn page)
    path_part: str = ""  # with `hosts`: the path must contain this (for example '/company/')
    transform: Callable[[str], str | None] | None = None  # applied last; None drops the item
    also: tuple[str, Callable[[str], str | None]] | None = None  # (field, derive): a second field from the same cited line
    split: Callable[[str], list[str]] = split_items  # with `many`: how one line is cut into items
    official_only: bool = False  # kept only when the cited page is the company's own site or a government site
    on_page: bool = False  # an address, email or phone: kept only when the cited page, read by us, really has it


@dataclass(frozen=True)
class ProfileQuestion:
    label: str  # the prompt's name in the cost report
    prompt: Callable[[PublicCompanyFacts], str]
    slots: tuple[Slot, ...]
    one_person_each: tuple[str, ...] = ()  # fields one name (or one address or number) may fill only once between them
    repeat_gap: str = "The search named the same person as for another buying role; no separate person was found."  # said when that happens


@dataclass(frozen=True)
class ProfileItem:
    key: str
    value: str
    line: str
    citation: Citation


def _clean(value: str) -> str:
    return re.sub(r"\s+", " ", value.replace("**", "")).strip(" \t.,;*")


def _value(slot: Slot, text: str, own_domain: str) -> str | None:
    value = _clean(text)
    if not value or value.casefold() in NOT_ANSWERS or NO_INFORMATION.search(value) or len(value.split()) > slot.max_words or len(value) > 250:
        return None
    if slot.url and slot.hosts:
        parts = urlsplit(value if "://" in value else f"https://{value}")
        host = normalize_domain(parts.hostname or "")
        if " " in value or parts.scheme not in ("http", "https") or not any(host == h or host.endswith("." + h) for h in slot.hosts) or slot.path_part not in parts.path:
            return None
        return f"https://{host}{parts.path}".rstrip("/")
    if slot.url:
        parts = urlsplit(value if "://" in value else f"https://{value}")
        host = normalize_domain(parts.hostname or "")
        own = normalize_domain(own_domain or "")
        if parts.scheme not in ("http", "https") or not own or not (host == own or host.endswith("." + own)) or " " in value:
            return None
        return f"{parts.scheme}://{parts.netloc}{parts.path}".rstrip("/") or None
    if "http" in value.casefold() or is_bare_answer(value) or is_call_to_action(value):
        return None
    return slot.transform(value) if slot.transform else value


def parse_profile(answer: GroundedAnswer, slots: tuple[Slot, ...], own_domain: str) -> list[ProfileItem]:
    """Items from the answer lines that start with one of the slot labels and that Google ties to a cited page. A single-value slot
    keeps its first acceptable line; a `many` slot keeps up to ten distinct items (a line may hold a comma-separated list)."""
    by_label = {slot.label: slot for slot in slots}
    found: list[ProfileItem] = []
    taken: set[str] = set()
    seen: dict[str, set[str]] = {}
    for support in answer.supports:
        for raw in support.text.splitlines():
            line = raw.strip(" \t*-•")
            label, separator, rest = line.partition(":")
            slot = by_label.get(label.strip(" *").casefold())
            citations = [answer.citations[i] for i in support.citations if i < len(answer.citations)]
            citations = [citation for citation in citations if not is_user_generated(citation.domain)]
            if slot is not None and slot.official_only:
                citations = [c for c in citations if source_type_for(c.domain, own_domain) in (SourceType.OFFICIAL_COMPANY, SourceType.GOVERNMENT_REGISTRY)]
            if not separator or slot is None or not citations or slot.key in taken:
                continue
            for part in (slot.split(rest) if slot.many else [rest]):
                value = _value(slot, part, own_domain)
                items = seen.setdefault(slot.key, set())
                if value is None or value.casefold() in items or len(items) >= (MAX_MANY if slot.many else 1):
                    continue
                items.add(value.casefold())
                found.append(ProfileItem(slot.key, value, line, citations[0]))
            if not slot.many and slot.key in seen:
                taken.add(slot.key)
    return found


def _same(name: str) -> str:
    return normalize_name(name).replace(" ", "")


RETURNS_PAGE = re.compile(r"return|refund|shipping", re.I)
PHONE_LIKE = re.compile(r"\+?\(?\d[\d ()\-.]{5,}\d")


def value_on_page(context: StepContext, url: str, value: str) -> bool:
    """Is the address, email or phone number written on the cited page? Google's tie between an answer line and a page has proved
    wrong, so the page is read. An address needs its street number with the word after it, and its postal code."""
    page = context.read_page(context.resolve_citation(url) or url, allow_pdf=True).page
    if page is None:
        return False
    links = [link for link, _ in page.links]
    if "@" in value:
        return any(value.casefold() in text.casefold() for text in [page.text, *links])
    if PHONE_LIKE.fullmatch(value):
        wanted = re.sub(r"\D", "", value)[-10:]
        written = PHONE_LIKE.findall(page.text) + [link[4:] for link in links if link.lower().startswith("tel:")]
        return any(re.sub(r"\D", "", number).endswith(wanted) for number in written)
    words = re.findall(r"[a-z0-9]+", value.casefold())
    numbered = [i for i, word in enumerate(words) if any(ch.isdigit() for ch in word)]
    if not numbered or RETURNS_PAGE.search(urlsplit(page.url).path):  # where to send goods back is not the office
        return False
    text = f" {' '.join(re.findall(r'[a-z0-9]+', page.text.casefold()))} "
    street = " ".join(words[numbered[0]:numbered[0] + 2])
    return f" {street} " in text and f" {words[numbered[-1]]} " in text


def find_profile(context: StepContext, company, writer: ClaimWriter, question: ProfileQuestion, own_domain: str | None) -> int:
    """Asks the step's question once when any of its fields is still empty, and stores what Google cites for the empty ones.
    Returns the number of claims stored."""
    keys = {slot.key for slot in question.slots}
    needed = keys - writer.keys_stored - filled_keys(company, keys)  # an earlier step, run or source may have answered
    if not needed:
        return 0
    facts = public_facts(company)
    try:
        answer = context.ask(question.prompt(facts), label=question.label, fields_asked=len(needed))
    except GroundedBudgetExhausted:
        return 0
    if not answer.usable:
        return 0
    writer.extracted_by = writer.extracted_by or f"gemini:{context.model or 'unknown'}"
    stored = 0
    names = {_same(str(value)) for value in EvidenceClaim.objects.filter(
        company=company, field_definition__field_key__in=question.one_person_each, superseded_by__isnull=True, value__isnull=False,
    ).values_list("value", flat=True)}
    slots = {slot.key: slot for slot in question.slots}
    for item in parse_profile(answer, question.slots, own_domain or ""):
        if item.key not in needed:
            continue
        if item.key in question.one_person_each:
            if _same(item.value) in names:
                open_gap(company, FieldDefinition.get_live(item.key), GapReason.NEEDS_VERIFICATION,
                         question.repeat_gap, context.run)
                continue
            names.add(_same(item.value))
        if slots[item.key].on_page and not value_on_page(context, item.citation.url, item.value):
            logger.info("A value not found on its cited page was not stored: field_key=%s company_id=%s", item.key, company.pk)
            continue
        source_type = source_type_for(item.citation.domain, own_domain or "")
        definition = FieldDefinition.get_live(item.key)
        number = definition is not None and definition.data_type == DataType.NUMBER and item.value.isdigit()
        value = int(item.value) if number else item.value
        claim = writer.claim_from_citation(definition, item.key, value, item.citation, item.line, source_type)
        stored += 1 if claim is not None else 0
        also = slots[item.key].also
        derived = also[1](item.value) if claim is not None and also is not None else None
        if derived is not None:  # the same line and page back it, so it is as good as the value it comes from
            stored += 1 if writer.claim_from_citation(FieldDefinition.get_live(also[0]), also[0], derived, item.citation, item.line, source_type) else 0
    logger.info("Profile search done: label=%s company_id=%s asked=%s stored=%s", question.label, company.pk, len(needed), stored)
    return stored
