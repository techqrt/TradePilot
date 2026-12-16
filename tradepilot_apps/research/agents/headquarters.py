"""Head office details from ONE grounded search: city, state, street address, country and the company's LinkedIn page.

A company's own pages often do not give them, and Google can answer from LinkedIn, Wikipedia, registries and directories. Each line
is kept only when Google ties it to a cited page (the claim's source is that page; it stays UNVERIFIED) and the value looks like
what its label says. A field the company's own pages already answered in this run is not asked for again. The company's main
phone number is not collected: the dictionary has no field for it."""

import logging
import re
from dataclasses import dataclass

from tradepilot_apps.common.countries import country_code
from tradepilot_apps.common.models import SourceType
from tradepilot_apps.common.normalizers import normalize_domain
from tradepilot_apps.dictionary.models import FieldDefinition
from tradepilot_apps.evidence.models import EvidenceClaim
from tradepilot_apps.research.agents.common import ClaimWriter
from tradepilot_apps.research.agents.identity import spaceless
from tradepilot_apps.research.providers.base import Citation, GroundedAnswer
from tradepilot_apps.research.providers.public_facts import PublicCompanyFacts, public_facts
from tradepilot_apps.research.services.handlers import GroundedBudgetExhausted, StepContext

logger = logging.getLogger(__name__)

F_CITY = "company.city"
F_STATE = "company.state_province"
F_ADDRESS = "company.corporate_office_address"
F_COUNTRY = "company.country"
F_LINKEDIN = "digital.company_linkedin_page"
KEYS = {"city": F_CITY, "state": F_STATE, "province": F_STATE, "address": F_ADDRESS, "country": F_COUNTRY, "linkedin": F_LINKEDIN}
US_STATE_ZIP = re.compile(r",\s*[A-Z]{2}\s+\d{5}")  # a US address carries its own city, state and ZIP
US_ZIP_END = re.compile(r",\s*(?:AL|AK|AZ|AR|CA|CO|CT|DE|DC|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY)\s+\d{5}(?:-\d{4})?(?:,\s*(?:USA|US|United States))?$")
# full names only; "Georgia" is also a country, so it proves nothing
US_STATES = {"alabama", "alaska", "arizona", "arkansas", "california", "colorado", "connecticut", "delaware", "florida", "hawaii", "idaho",
             "illinois", "indiana", "iowa", "kansas", "kentucky", "louisiana", "maine", "maryland", "massachusetts", "michigan", "minnesota",
             "mississippi", "missouri", "montana", "nebraska", "nevada", "new hampshire", "new jersey", "new mexico", "new york",
             "north carolina", "north dakota", "ohio", "oklahoma", "oregon", "pennsylvania", "rhode island", "south carolina", "south dakota",
             "tennessee", "texas", "utah", "vermont", "virginia", "washington", "west virginia", "wisconsin", "wyoming"}
FIELD_KEYS = (F_CITY, F_STATE, F_ADDRESS, F_COUNTRY, F_LINKEDIN)
LINKEDIN_COMPANY = re.compile(r"https?://(?:[a-z]{2,3}\.)?linkedin\.com/company/([A-Za-z0-9_%.\-]+)", re.I)
NOT_ANSWERS = {"unknown", "n/a", "na", "none", "not available", "not known", "not specified", "unavailable", "-"}
DIRECTORIES = {"zoominfo.com", "dnb.com", "crunchbase.com", "opencorporates.com", "bizapedia.com", "rocketreach.co", "apollo.io", "bloomberg.com",
               "craft.co", "skrapp.io", "owler.com", "pitchbook.com", "cbinsights.com", "growjo.com", "leadiq.com", "lusha.com", "signalhire.com"}


@dataclass(frozen=True)
class HqItem:
    key: str
    value: str
    line: str
    citation: Citation


def build_headquarters_prompt(facts: PublicCompanyFacts) -> str:
    """A plain question first, the format after (a command-style prompt made the model answer without searching)."""
    return (
        f"Where is {facts.as_subject()} headquartered? Answer as a bulleted list, one bullet per item, each starting with "
        "`City:`, `State:` (or province), `Address:` (the street address of the head office), `Country:` or `LinkedIn:` (the address "
        "of the company's LinkedIn page), followed by the value. Only the head office. Leave out anything you do not know."
    )


def build_headquarters_retry_prompt(facts: PublicCompanyFacts) -> str:
    """The shorter question used once more when the first one ran no search."""
    return (
        f"Where is {facts.as_subject()} headquartered? Answer as a bulleted list; start each bullet with `City:`, `State:`, `Address:`, "
        "`Country:` or `LinkedIn:`."
    )


def source_type_for(domain: str, own_domain: str) -> str:
    site, own = normalize_domain(domain), normalize_domain(own_domain or "")
    if own and (site == own or site.endswith("." + own)):
        return SourceType.OFFICIAL_COMPANY
    if site == "linkedin.com" or site.endswith(".linkedin.com"):
        return SourceType.PROFESSIONAL_NETWORK
    if site.endswith(".gov") or ".gov." in site:
        return SourceType.GOVERNMENT_REGISTRY
    if site in DIRECTORIES:
        return SourceType.B2B_DIRECTORY
    return SourceType.NEWS_PRESS  # an encyclopedia or a news page: the closest existing category (owner to confirm)


def _clean(value: str) -> str:
    return re.sub(r"\s+", " ", value.replace("**", "")).strip(" \t.,;*")


def _value_for(key: str, rest: str, company_name: str) -> str | None:
    """The value of one line when it looks like what its label says, else None."""
    value = _clean(rest)
    if not value or value.casefold() in NOT_ANSWERS:
        return None
    if key == F_LINKEDIN:
        match = LINKEDIN_COMPANY.search(value)
        slug = match.group(1).rstrip(".").casefold() if match else ""
        core = spaceless(" ".join(company_name.split()[:2]))
        return f"https://www.linkedin.com/company/{match.group(1).rstrip('.')}" if match and len(core) >= 3 and (core in spaceless(slug) or spaceless(slug) in core) else None
    if "http" in value.casefold() or len(value) > 250:
        return None
    if key == F_COUNTRY:
        return country_code(value)
    if key == F_ADDRESS:
        return value if len(value) >= 8 and any(ch.isdigit() for ch in value) else None
    return value if 2 <= len(value) <= 60 and not any(ch.isdigit() for ch in value) else None  # a city or a state


def parse_headquarters(answer: GroundedAnswer, company_name: str) -> dict[str, HqItem]:
    """The first acceptable line for each field: it starts with a known label, looks like that label, and is tied by Google to a
    cited page (a LinkedIn address must be tied to a linkedin.com page)."""
    found: dict[str, HqItem] = {}
    for support in answer.supports:
        for raw in support.text.splitlines():
            line = raw.strip(" \t*-•")
            label, separator, rest = line.partition(":")
            key = KEYS.get(label.strip(" *").casefold())
            citations = [answer.citations[i] for i in support.citations if i < len(answer.citations)]
            if not separator or key is None or key in found or not citations:
                continue
            value = _value_for(key, rest, company_name)
            citation = next((c for c in citations if normalize_domain(c.domain).endswith("linkedin.com")), None) if key == F_LINKEDIN else citations[0]
            if value is None or citation is None:
                continue
            found[key] = HqItem(key, value, line, citation)
    city, address = found.get(F_CITY), found.get(F_ADDRESS)
    if city and address and US_STATE_ZIP.search(address.value) and city.value.casefold() not in address.value.casefold():
        del found[F_ADDRESS]  # an address that names another place than the city found beside it: keep neither guess
    if F_COUNTRY not in found:  # a cited US state or US address says the country, even when Google tied no page to a Country line
        state, address = found.get(F_STATE), found.get(F_ADDRESS)
        proof = state if state and state.value.casefold() in US_STATES else address if address and US_ZIP_END.search(address.value) else None
        if proof is not None:
            found[F_COUNTRY] = HqItem(F_COUNTRY, "US", proof.line, proof.citation)
    return found


def find_headquarters(context: StepContext, company, writer: ClaimWriter, own_domain: str | None) -> int:
    """Asks once for whatever head-office details are still missing in this run, and stores what Google cites. Returns the number of
    claims stored. Never raises for a provider that found nothing; the caller opens the gaps."""
    answered = set(EvidenceClaim.objects.filter(company=company, research_run=context.run, field_definition__field_key__in=FIELD_KEYS)
                   .values_list("field_definition__field_key", flat=True))
    needed = [key for key in FIELD_KEYS if key not in answered and key not in writer.keys_stored]
    if not needed:
        return 0
    try:
        facts = public_facts(company)
        answer = context.ask(build_headquarters_prompt(facts), label="company.find_headquarters", fields_asked=len(needed),
                             retry_prompt=build_headquarters_retry_prompt(facts))
    except GroundedBudgetExhausted:
        return 0
    if not answer.usable:
        return 0
    writer.extracted_by = writer.extracted_by or f"gemini:{context.model or 'unknown'}"
    stored = 0
    for key, item in parse_headquarters(answer, company.display_name).items():
        if key not in needed:
            continue
        claim = writer.claim_from_citation(FieldDefinition.get_live(key), key, item.value, item.citation, item.line,
                                           source_type_for(item.citation.domain, own_domain or ""))
        stored += 1 if claim is not None else 0
    logger.info("Headquarters search done: company_id=%s asked=%s stored=%s", company.pk, len(needed), stored)
    return stored
