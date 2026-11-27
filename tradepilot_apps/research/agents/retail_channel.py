"""The RETAIL_CHANNEL agent: which retailers and marketplaces sell the company's products. A website seldom lists them, so this step
uses ONE grounded search. The evidence for each retailer is a line of the search answer and the page Google cites for that line
(Google ties each line to its page). An online listing proves an online listing only: it never becomes proof of physical stores."""

import logging
import re
from dataclasses import dataclass

from tradepilot_apps.common.models import AgentType, EvidenceScope, SourceType
from tradepilot_apps.common.normalizers import normalize_domain
from tradepilot_apps.companies.models import Company
from tradepilot_apps.dictionary.models import FieldDefinition
from tradepilot_apps.research.agents.common import ClaimWriter, known_domain, open_gap
from tradepilot_apps.research.agents.identity import spaceless
from tradepilot_apps.research.agents.search_profile import ProfileQuestion, Slot, find_profile
from tradepilot_apps.research.models import GapReason
from tradepilot_apps.research.providers.base import Citation, GroundedAnswer
from tradepilot_apps.research.providers.public_facts import PublicCompanyFacts, public_facts
from tradepilot_apps.research.services.handlers import GroundedBudgetExhausted, StepContext, StepHandler, StepResult, register

logger = logging.getLogger(__name__)

FIELD_RETAILERS = "channels.key_retail_customers"
FIELD_MARKETPLACES = "channels.marketplaces"
FIELD_STORES = "channels.retail_store_presence"
FIELD_STORE_COUNT = "channels.number_of_stores"
# Names are compared in lower case without spaces or hyphens (`made-in-china.com` -> `madeinchina`).
B2B_MARKETPLACES = {"faire", "alibaba", "indiamart", "tradeindia", "exportersindia", "thomasnet", "globalsources", "madeinchina", "dhgate",
                    "tradekey", "ec21", "kompass"}
MARKETPLACES = {"amazon", "etsy", "ebay", "aliexpress", "temu", "wish", *B2B_MARKETPLACES}  # a B2B marketplace is a marketplace too
MAX_SELLERS = 12


@dataclass(frozen=True)
class Seller:
    name: str
    where: str  # what the answer line says: online, in stores, ...
    line: str
    citation: Citation


def build_retail_prompt(facts: PublicCompanyFacts) -> str:
    """A plain question first, the format after: the same request worded as a command made the model answer without searching
    (see `news_events.build_news_prompt`)."""
    return (
        f"Which retailers or marketplaces sell the products of {facts.as_subject()}? "
        "Answer as a bulleted list, one bullet per retailer. Start each bullet with the retailer's name, then a colon and "
        "`online`, `in stores` or `online and in stores`, saying where it is sold. Do not list the company's own website."
    )


def build_retail_retry_prompt(facts: PublicCompanyFacts) -> str:
    """The shorter question used once more when the first one ran no search."""
    return (
        f"Where are the products of {facts.as_subject()} sold (retailers, marketplaces)? Answer as a bulleted list; start each bullet "
        "with the seller's name, then a colon and `online`, `in stores` or `online and in stores`."
    )


def label_matches_name(domain: str, name: str) -> bool:
    """The cited site is that retailer's own site: its first domain label and the retailer's name contain one another."""
    label = normalize_domain(domain).split(".")[0].replace("-", "")
    core = spaceless(name)
    return len(label) >= 3 and len(core) >= 3 and (label in core or core in label)


def parse_sellers(answer: GroundedAnswer, own_domain: str) -> list[Seller]:
    """One seller per answer line that Google ties to a page of that same retailer. A line with no support, or supported only by
    pages of other sites, is not evidence and is dropped."""
    found: list[Seller] = []
    seen: set[str] = set()
    for support in answer.supports:
        for raw_line in support.text.splitlines():
            line = raw_line.strip(" \t*-•")
            name, separator, where = line.partition(":")
            name = re.sub(r"\s+", " ", name).strip()
            if not separator or not 2 <= len(name) <= 60 or "http" in name.casefold():
                continue
            citation = next((answer.citations[i] for i in support.citations
                             if i < len(answer.citations) and label_matches_name(answer.citations[i].domain, name)), None)
            if citation is None or normalize_domain(citation.domain) == normalize_domain(own_domain):
                continue
            key = spaceless(name)
            if key in seen:
                continue
            seen.add(key)
            found.append(Seller(name, where.strip().lower(), line, citation))
    return found[:MAX_SELLERS]


def _count(value: str) -> str | None:
    match = re.search(r"\d[\d,]*", value)
    return match.group().replace(",", "") if match else None


STORE_QUESTION = ProfileQuestion(
    label="retail.find_stores",
    prompt=lambda facts: (
        f"Does {facts.as_subject()} have its own physical stores, and how many? Search for its store locator or store list. Answer as a "
        "bulleted list; start each bullet with `Stores:` (the number of its own stores, as a number) or `Store presence:` (where its stores "
        "are, one short sentence). Leave a bullet out when it has no public store information."
    ),
    slots=(Slot("stores", FIELD_STORE_COUNT, max_words=6, transform=_count), Slot("store presence", FIELD_STORES, max_words=20)),
)


class RetailChannelHandler(StepHandler):
    agent_type = AgentType.RETAIL_CHANNEL

    def run(self, context: StepContext) -> StepResult:
        company = Company.objects.get(pk=context.company_id)
        definitions = {key: FieldDefinition.get_live(key) for key in (FIELD_RETAILERS, FIELD_MARKETPLACES, FIELD_STORES, FIELD_STORE_COUNT)}
        writer = ClaimWriter(company, context.run, "")
        sellers: list[Seller] = []
        try:
            facts = public_facts(company)
            answer = context.ask(build_retail_prompt(facts), label="retail.find_retailers", fields_asked=2, retry_prompt=build_retail_retry_prompt(facts))
            writer.extracted_by = f"gemini:{context.model or 'unknown'}"
            sellers = parse_sellers(answer, known_domain(company)) if answer.usable else []
            why = "The search found no retailer with a page of its own." if answer.usable else "The search returned no cited page."
        except GroundedBudgetExhausted:
            why = "No grounded search was left in this run."
        for seller in sellers:
            site = spaceless(seller.citation.domain.split(".")[0])
            marketplace = spaceless(seller.name) in MARKETPLACES or site in MARKETPLACES
            key = FIELD_MARKETPLACES if marketplace else FIELD_RETAILERS
            kind = SourceType.B2B_DIRECTORY if site in B2B_MARKETPLACES else SourceType.RETAILER_WEBSITE
            writer.claim_from_citation(definitions[key], key, seller.name, seller.citation, seller.line, kind, EvidenceScope.ONLINE_LISTING)
        for key in (FIELD_RETAILERS, FIELD_MARKETPLACES):
            if key not in writer.keys_stored:
                open_gap(company, definitions[key], GapReason.UNKNOWN, why, context.run)
        find_profile(context, company, writer, STORE_QUESTION, known_domain(company))  # keywords 'stores', 'store locator'
        # A listing on a retailer's website is not proof of a physical store: a claim here stays UNVERIFIED, and without one the gap stays open.
        for key in (FIELD_STORES, FIELD_STORE_COUNT):
            if key in writer.keys_stored:
                continue
            open_gap(company, definitions[key], GapReason.NEEDS_VERIFICATION,
                     "Online listings do not prove physical stores; this needs store-level evidence (a store locator or a store visit).",
                     context.run)
        logger.info("Retail step done: company_id=%s sellers=%s", company.pk, len(sellers))
        return StepResult(added_evidence=writer.stored > 0)


def register_retail_channel() -> None:
    register(RetailChannelHandler())
