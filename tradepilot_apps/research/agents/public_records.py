"""Two searches made the way a person would make them: "<company> LinkedIn" / "<company> Twitter", and the government business
registry. A profile address comes from a cited profile page, or from an answer line Google ties to any cited page (Google rarely
cites LinkedIn or X themselves), so it stays UNVERIFIED like every searched fact. It must carry the whole company name, so a namesake ("Parklife" for "Park Life Designs") is not taken. Registry facts are kept only when the legal name
the answer gives is the company's name."""

import logging
import re
from datetime import datetime
from urllib.parse import urlsplit

from tradepilot_apps.common.normalizers import normalize_domain
from tradepilot_apps.dictionary.models import FieldDefinition
from tradepilot_apps.research.agents.common import ClaimWriter, filled_keys
from tradepilot_apps.research.agents.headquarters import source_type_for
from tradepilot_apps.research.agents.identity import spaceless
from tradepilot_apps.research.agents.links import SOCIAL_NOT_PROFILES
from tradepilot_apps.research.agents.search_profile import ProfileQuestion, Slot, parse_profile
from tradepilot_apps.research.providers.public_facts import public_facts
from tradepilot_apps.research.services.handlers import GroundedBudgetExhausted, StepContext

logger = logging.getLogger(__name__)

LEGAL_SUFFIX = re.compile(r"[\s,]+(llc|l\.l\.c|inc|incorporated|ltd|limited|corp|corporation|co|company|gmbh|plc|llp)\.?$", re.I)


def name_core(name: str) -> str:
    return spaceless(LEGAL_SUFFIX.sub("", name.strip()))


def profile_url(url: str, hosts: tuple[str, ...], company_path: bool, name: str, domain: str) -> str | None:
    """The clean profile address when `url` is this company's own page on one of `hosts`, else None."""
    parts = urlsplit(url if "://" in url else f"https://{url}")
    host = normalize_domain(parts.hostname or "")
    if not any(host == h or host.endswith("." + h) for h in hosts):
        return None
    segments = [s for s in parts.path.split("/") if s]
    if company_path:
        if len(segments) < 2 or segments[0].lower() != "company":
            return None
        handle, clean = segments[1], f"https://www.linkedin.com/company/{segments[1]}"
    else:
        if not segments or segments[0].lower() in SOCIAL_NOT_PROFILES:
            return None
        handle, clean = segments[0], f"https://www.x.com/{segments[0]}"
    core, slug = name_core(name), spaceless(handle)
    own = spaceless(normalize_domain(domain or "").split(".")[0])
    if len(core) < 3 or not (slug.startswith(core) or (own and slug == own)):
        return None
    return clean


def social_question(label: str, site: str, word: str, key: str, hosts: tuple[str, ...], path_part: str) -> ProfileQuestion:
    return ProfileQuestion(
        label=label,
        prompt=lambda facts: (
            f"What is the {site} of {facts.as_subject()}? Search Google for \"{facts.name} {word}\". Answer with one bullet that starts "
            f"with `{word}:` followed by the address."
        ),
        slots=(Slot(word.lower(), key, url=True, hosts=hosts, path_part=path_part),),
    )


LINKEDIN_QUESTION = social_question("company.find_linkedin", "LinkedIn company page address", "LinkedIn",
                                    "digital.company_linkedin_page", ("linkedin.com",), "/company/")
TWITTER_QUESTION = social_question("company.find_twitter", "X (Twitter) account address", "Twitter",
                                   "digital.company_twitter_page", ("x.com", "twitter.com"), "")


def find_social(context: StepContext, company, writer: ClaimWriter, question: ProfileQuestion, domain: str | None) -> None:
    slot = question.slots[0]
    if slot.key in writer.keys_stored or filled_keys(company, context.run, {slot.key}):
        return
    try:
        answer = context.ask(question.prompt(public_facts(company)), label=question.label, fields_asked=1)
    except GroundedBudgetExhausted:
        return
    company_path = slot.path_part == "/company/"
    # first the pages Google cited (their real address), then an address written in a line tied to a cited page
    candidates = []
    for citation in answer.citations:
        site = normalize_domain(citation.domain)
        if any(site == h or site.endswith("." + h) for h in slot.hosts):
            candidates.append((context.resolve_citation(citation.url) or "", citation, "Found by searching Google"))
    candidates += [(item.value, item.citation, item.line) for item in parse_profile(answer, question.slots, domain or "")]
    for url, citation, quote in candidates:
        clean = profile_url(url, slot.hosts, company_path, company.display_name, domain or "")
        if clean is None:
            continue
        writer.extracted_by = writer.extracted_by or f"gemini:{context.model or 'unknown'}"
        writer.claim_from_citation(FieldDefinition.get_live(slot.key), slot.key, clean, citation, f"{quote}: {clean}",
                                   source_type_for(citation.domain, domain or ""))
        return


def iso_date(text: str) -> str | None:
    value = text.split("(")[0].strip(" .,")
    for pattern in ("%Y-%m-%d", "%B %d, %Y", "%b %d, %Y", "%d %B %Y", "%d %b %Y", "%m/%d/%Y"):
        try:
            return datetime.strptime(value, pattern).date().isoformat()
        except ValueError:
            continue
    return None


REGISTRY_QUESTION = ProfileQuestion(
    label="company.find_registry",
    prompt=lambda facts: (
        f"What does the government business registry say about {facts.as_subject()}? Search the official records (for example a Secretary "
        "of State or Companies House). Answer as a bulleted list; start each bullet with `Legal name:`, `Registration number:`, "
        "`Jurisdiction:`, `Registration authority:`, `Legal form:`, `Status:` or `Incorporation date:`. Leave out what you do not find."
    ),
    slots=(
        Slot("legal name", "identity.legal_name", max_words=12),
        Slot("registration number", "identity.registration_number", max_words=4),
        Slot("jurisdiction", "identity.jurisdiction", max_words=8),
        Slot("registration authority", "identity.registration_authority", max_words=15),
        Slot("legal form", "identity.legal_form", max_words=10),
        Slot("status", "identity.entity_status", max_words=4),
        Slot("incorporation date", "identity.incorporation_date", max_words=8, transform=iso_date),
    ),
)


def find_registry(context: StepContext, company, writer: ClaimWriter, domain: str | None) -> int:
    keys = {slot.key for slot in REGISTRY_QUESTION.slots}
    needed = keys - writer.keys_stored - filled_keys(company, context.run, keys)  # GLEIF's record comes first
    if "identity.legal_name" not in needed:
        return 0
    try:
        answer = context.ask(REGISTRY_QUESTION.prompt(public_facts(company)), label=REGISTRY_QUESTION.label, fields_asked=len(needed))
    except GroundedBudgetExhausted:
        return 0
    items = parse_profile(answer, REGISTRY_QUESTION.slots, domain or "") if answer.usable else []
    core = name_core(company.display_name)
    if len(core) < 3 or not any(i.key == "identity.legal_name" and name_core(i.value) == core for i in items):
        return 0  # no legal name, or another company's: none of the answer is kept
    writer.extracted_by = writer.extracted_by or f"gemini:{context.model or 'unknown'}"
    stored = 0
    for item in items:
        if item.key in needed:
            claim = writer.claim_from_citation(FieldDefinition.get_live(item.key), item.key, item.value, item.citation, item.line,
                                               source_type_for(item.citation.domain, domain or ""))
            stored += 1 if claim is not None else 0
    logger.info("Registry search done: company_id=%s stored=%s", company.pk, stored)
    return stored
