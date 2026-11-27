"""The COMPETITION agent: competitor brands, from ONE grounded search. A brand is kept only when Google ties its answer line to a
cited page that is not the company's own site. The competitive situation (who is stronger, why) is a judgement left to a person.
It never writes a `CompanyRelationship`: a recorded competitor is a person's decision, the claim is only the evidence."""

import logging
import re
from dataclasses import dataclass

from tradepilot_apps.common.models import AgentType, SourceType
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

F_COMPETITORS = "competition.main_competitor_brands"
F_SITUATION = "competition.competitive_situation"
MAX_COMPETITORS = 8


@dataclass(frozen=True)
class Competitor:
    name: str
    line: str
    citation: Citation


def build_competition_prompt(facts: PublicCompanyFacts) -> str:
    """A plain question first, the format after (see `news_events.build_news_prompt` for why)."""
    return (
        f"Who are the main competitor brands of {facts.as_subject()}? Brands that sell similar products to similar customers. "
        f"Answer as a bulleted list with one brand name per bullet and nothing else. Do not list {facts.name} itself."
    )


def build_competition_retry_prompt(facts: PublicCompanyFacts) -> str:
    return (
        f"Who are the competitors of {facts.as_subject()}? Answer as a bulleted list with one brand name per bullet and nothing else. "
        f"Do not list {facts.name} itself."
    )


def parse_competitors(answer: GroundedAnswer, company_name: str, own_domain: str) -> list[Competitor]:
    own, own_site = spaceless(company_name), normalize_domain(own_domain or "")
    found: list[Competitor] = []
    seen: set[str] = set()
    for support in answer.supports:
        for raw in support.text.splitlines():
            name = re.sub(r"\s+", " ", raw.strip(" \t*-•0123456789.)")).strip()
            citation = next((answer.citations[i] for i in support.citations if i < len(answer.citations)), None)
            key = spaceless(name)
            if (citation is None or not 2 <= len(name) <= 60 or ":" in name or "http" in name.casefold() or len(key) < 2
                    or (len(own) >= 3 and own in key) or (len(key) >= 6 and key in own) or key in seen or (own_site and normalize_domain(citation.domain) == own_site)):
                continue
            seen.add(key)
            found.append(Competitor(name, name, citation))
    return found[:MAX_COMPETITORS]


SITUATION_QUESTION = ProfileQuestion(
    label="competition.find_situation",
    prompt=lambda facts: (
        f"How does {facts.as_subject()} compare with its competitors? Answer with one bullet that starts with `Competitive position:` "
        "followed by one or two short sentences on its market position, strengths and weaknesses against its competitors."
    ),
    slots=(Slot("competitive position", F_SITUATION, max_words=45),),
)


class CompetitionHandler(StepHandler):
    agent_type = AgentType.COMPETITION

    def run(self, context: StepContext) -> StepResult:
        company = Company.objects.get(pk=context.company_id)
        definitions = {key: FieldDefinition.get_live(key) for key in (F_COMPETITORS, F_SITUATION)}
        writer = ClaimWriter(company, context.run, "")
        found: list[Competitor] = []
        try:
            facts = public_facts(company)
            answer = context.ask(build_competition_prompt(facts), label="competition.find_competitors", fields_asked=1,
                                 retry_prompt=build_competition_retry_prompt(facts))
            writer.extracted_by = f"gemini:{context.model or 'unknown'}"
            found = parse_competitors(answer, company.display_name, known_domain(company) or "") if answer.usable else []
            why = "The search found no competitor brand with a page of its own." if answer.usable else "The search returned no cited page."
        except GroundedBudgetExhausted:
            why = "No grounded search was left in this run."
        for competitor in found:
            # The page is a general web page, not a directory or a competitor's own site: NEWS_PRESS is the closest category.
            writer.claim_from_citation(definitions[F_COMPETITORS], F_COMPETITORS, competitor.name, competitor.citation, competitor.line,
                                       SourceType.NEWS_PRESS)
        if F_COMPETITORS not in writer.keys_stored:
            open_gap(company, definitions[F_COMPETITORS], GapReason.UNKNOWN, why, context.run)
        find_profile(context, company, writer, SITUATION_QUESTION, known_domain(company))  # keywords 'competitors', 'market position'
        if F_SITUATION not in writer.keys_stored:
            open_gap(company, definitions[F_SITUATION], GapReason.NEEDS_VERIFICATION,
                     "No cited page described the competitive situation; the competitor brands found are listed as evidence only.", context.run)
        logger.info("Competition step done: company_id=%s competitors=%s", company.pk, len(found))
        return StepResult(added_evidence=writer.stored > 0)


def register_competition() -> None:
    register(CompetitionHandler())
