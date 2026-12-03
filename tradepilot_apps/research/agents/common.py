"""What every research step that reads a company's own website shares: finding the site, reading its pages, checking a model's
facts against the page text, writing evidence claims, and keeping the list of gaps honest."""

import json
import logging
import re
from dataclasses import dataclass

from django.utils import timezone

from tradepilot_apps.common.exceptions import ValidationErrors
from tradepilot_apps.common.models import ComplianceStatus, ProviderCode, QueryOutcome, SourceType
from tradepilot_apps.common.normalizers import normalize_domain
from tradepilot_apps.companies.models import Company
from tradepilot_apps.dictionary.models import FieldDefinition
from tradepilot_apps.dictionary.value_validation import validate_field_value
from tradepilot_apps.evidence.models import ErasedPerson, EvidenceClaim, Source
from tradepilot_apps.evidence.services.evidence_intake import EvidenceIntake
from tradepilot_apps.research.agents.quality import is_user_generated
from tradepilot_apps.research.models import GapStatus, ResearchGap
from tradepilot_apps.research.providers.website import FetchedPage, pick_pages  # noqa: F401 (FetchedPage is re-exported)

logger = logging.getLogger(__name__)

MAX_PAGES = 3
IDENTITY_DOMAIN_KEY = "identity.website_domain"


@dataclass(frozen=True)
class Fact:
    value: str
    page: FetchedPage
    quote: str


def parse_json(text: str) -> dict | None:
    cleaned = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    try:
        data = json.loads(cleaned)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def page_text(page: FetchedPage) -> str:
    return " ".join([page.title, *page.headings, page.text])


STOP_WORDS = {
    "a", "an", "and", "the", "of", "in", "to", "for", "with", "its", "our", "it", "is", "are", "as", "at", "by", "on", "or", "from",
    "that", "this", "their", "they", "we", "you", "your", "us", "be", "has", "have", "can", "all", "any",
}
MIN_SUPPORT = 0.5  # at least this share of the answer's words must be words of the quote


def _words(text: str) -> set[str]:
    """Lower-case words without common words, with a plural 's' folded away (sells ~ sell)."""
    found = {word for word in re.findall(r"[a-z0-9]+", text.casefold()) if word not in STOP_WORDS}
    return {word[:-1] if len(word) > 3 and word.endswith("s") else word for word in found}


def supported_by_quote(value: str, quote: str) -> bool:
    """The answer must be said by its quote: most of its words are words of the quote. This catches an answer that goes beyond
    its own evidence ('sells its own brand' under a quote that only says the company offers pet bowls). It cannot judge meaning;
    a person still reads the quote next to the claim."""
    needed, available = _words(value), _words(quote)
    numbers = {word for word in needed if any(char.isdigit() for char in word)}
    if not numbers <= available:
        return False  # a year, a number or a postcode in the answer must be in the quote exactly
    return not needed or len(needed & available) / len(needed) >= MIN_SUPPORT


def checked_quote(item, pages: list[FetchedPage]) -> tuple[FetchedPage, str] | None:
    """The page and quote of a model's answer, if the quote really is on the page it names."""
    if not isinstance(item, dict):
        return None
    quote, number = item.get("quote"), item.get("page")
    if not isinstance(quote, str) or isinstance(number, bool) or not isinstance(number, int):
        return None
    if len(quote.strip()) < 6 or not 1 <= number <= len(pages):
        return None
    page = pages[number - 1]
    if " ".join(quote.casefold().split()) not in " ".join(page_text(page).casefold().split()):
        return None
    return page, quote.strip()


def checked_fact(item, pages: list[FetchedPage], *, words_from_quote: bool = False) -> Fact | None:
    """A fact counts only if its quote really is on the page it names. With `words_from_quote` the answer must also be made
    of the quote's own words (used for free-text answers; not for a code such as a country, which is derived from the quote)."""
    if not isinstance(item, dict):
        return None
    value, quote, number = item.get("value"), item.get("quote"), item.get("page")
    if not isinstance(value, str) or not isinstance(quote, str) or isinstance(number, bool) or not isinstance(number, int):
        return None
    if not value.strip() or len(quote.strip()) < 6 or not 1 <= number <= len(pages):
        return None
    page = pages[number - 1]
    if " ".join(quote.casefold().split()) not in " ".join(page_text(page).casefold().split()):
        return None
    if words_from_quote and not supported_by_quote(value, quote):
        return None
    return Fact(value.strip(), page, quote.strip())


def open_gap(company: Company, definition: FieldDefinition | None, reason: str, description: str, run) -> None:
    """One open gap per company, field and reason: asking again refreshes the text instead of piling up rows."""
    existing = ResearchGap.objects.filter(company=company, field_definition=definition, reason=reason, status=GapStatus.OPEN).first()
    if existing is not None:
        ResearchGap.objects.filter(pk=existing.pk).update(description=description[:2000], run=run)
        return
    ResearchGap.objects.create(
        company=company, field_definition=definition, reason=reason, description=description[:2000], run=run,
        recommended_research="Check the company's website and a second independent source.",
    )


def close_gaps(company: Company, definition: FieldDefinition, claim) -> None:
    """A claim answers the open gaps of its own field: they are marked resolved by that claim (and stay on record)."""
    for gap in ResearchGap.objects.filter(company=company, field_definition=definition, status=GapStatus.OPEN):
        gap.status = GapStatus.RESOLVED
        gap.resolved_by_claim = claim
        gap.save()


def known_domain(company: Company) -> str:
    """The company's website domain: the one a person typed, else the one earlier research found. Empty when there is none."""
    if company.primary_domain:
        return normalize_domain(company.primary_domain)
    claim = (
        EvidenceClaim.objects.filter(company=company, field_definition__field_key=IDENTITY_DOMAIN_KEY, superseded_by__isnull=True, value__isnull=False)
        .order_by("-claim_id").first()
    )
    return normalize_domain(str(claim.value)) if claim else ""


def read_site(context, domain: str, label_prefix: str = "identity", pattern=None) -> list[FetchedPage]:
    """The home page (https, then http if the site is down) and up to two more pages that look useful, or that match `pattern`."""
    home = None
    for scheme in ("https", "http"):
        result = context.read_page(f"{scheme}://{domain}/", label=f"{label_prefix}.home_page")
        if result.page is not None:
            home = result.page
            break
        if result.refusal is not None and result.refusal.outcome != QueryOutcome.UNAVAILABLE:
            return []  # refused (robots, address rules, missing page): do not try another way in
    if home is None:
        return []
    pages = [home]
    for url in pick_pages(home, MAX_PAGES - 1, pattern):
        result = context.read_page(url, label=f"{label_prefix}.extra_page")
        if result.page is not None:
            pages.append(result.page)
    return pages


def _was_erased(value) -> bool:
    """A value that names, or holds the address of, a person who asked to be erased ('Name', or 'Name, Title, email')."""
    for item in value if isinstance(value, list) else [value]:
        if isinstance(item, str) and (ErasedPerson.blocks(name=item.split(",")[0]) or any(
                ErasedPerson.blocks(email=found) for found in re.findall(r"[^\s,;]+@[^\s,;]+", item))):
            return True
    return False


class ClaimWriter:
    """Writes evidence claims for one step: one `Source` row per page (reused if the same page was already stored), the claim
    through the evidence service, and the closing of the gaps the claim answers."""

    def __init__(self, company: Company, run, extracted_by: str) -> None:
        self.company, self.run, self.extracted_by = company, run, extracted_by
        self.stored = 0
        self.keys_stored: set[str] = set()
        self._sources: dict[str, Source] = {}

    def source_for(self, page: FetchedPage) -> Source:
        if page.url not in self._sources:
            existing = Source.objects.filter(url=page.url, content_hash=page.content_hash, provider=ProviderCode.WEBSITE_FETCH).first()
            self._sources[page.url] = existing or Source.objects.create(
                source_type=SourceType.OFFICIAL_COMPANY, url=page.url, title=page.title or page.host, publisher=page.host,
                provider=ProviderCode.WEBSITE_FETCH, retrieved_at=page.fetched_at, content_hash=page.content_hash,
                compliance_status=ComplianceStatus.PUBLIC_SOURCE,
            )
        return self._sources[page.url]

    def claim(self, definition: FieldDefinition | None, key: str, value, page: FetchedPage, quote: str, *, by_model: bool = True):
        """Stores one claim from a page we read. Returns it, or None when the dictionary row is missing (a gap is opened) or the
        value is not valid. `by_model` is False for a fact our own code read straight off a page (a link): it is then not
        flagged as AI-generated."""
        return self._write(
            definition, key, value, self.source_for(page), SourceType.OFFICIAL_COMPANY, quote, page.fetched_at,
            by_model=by_model, scope=None,
        )

    def claim_from_citation(self, definition, key, value, citation, quote: str, source_type: str, scope: str | None = None):
        """Stores one claim whose evidence is a page Google cited for a sentence of its answer (`quote`). We did not read that
        page ourselves, so the source says who cited it (the search provider) and the claim stays UNVERIFIED."""
        if is_user_generated(citation.domain):
            logger.info("A claim cited only to a user-generated site was not stored: field_key=%s", key)
            return None
        existing = Source.objects.filter(url=citation.url, provider=ProviderCode.LLM_WEB_SEARCH, source_type=source_type).first()
        source = existing or Source.objects.create(
            source_type=source_type, url=citation.url, title=(citation.domain or citation.title or "cited page")[:500],
            publisher=citation.domain or None, provider=ProviderCode.LLM_WEB_SEARCH, retrieved_at=timezone.now(),
            compliance_status=ComplianceStatus.PUBLIC_SOURCE,
        )
        return self._write(definition, key, value, source, source_type, quote, timezone.now(), by_model=True, scope=scope)

    def claim_from_registry(self, definition, key, value, source, source_type: str, quote: str):
        """Stores one claim our own code copied from a registry's record (no model)."""
        return self._write(definition, key, value, source, source_type, quote, timezone.now(), by_model=False, scope=None,
                           reader=self.extracted_by)

    def _write(self, definition, key, value, source, source_type, quote, verified_at, *, by_model: bool, scope,
               reader: str = "TradePilot website reader"):
        if definition is None:
            open_gap(self.company, None, "UNAVAILABLE", f"The dictionary field {key} is not loaded.", self.run)
            return None
        if key.startswith("people.") and _was_erased(value):
            logger.info("A claim naming an erased person was not stored: field_key=%s", key)
            return None
        try:
            clean = validate_field_value(definition, value)
        except ValidationErrors:
            logger.info("A researched value was not valid for its field: field_key=%s", key)
            return None
        added = EvidenceIntake.add_claim(
            company=self.company, definition=definition, value=clean, source_type=source_type, source=source,
            research_run=self.run, supporting_evidence=quote, last_verified_at=verified_at, is_ai_generated=by_model,
            extracted_by=self.extracted_by if by_model else reader, evidence_scope=scope,
        )
        close_gaps(self.company, definition, added)
        self.stored += 1
        self.keys_stored.add(key)
        return added
