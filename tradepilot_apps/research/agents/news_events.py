"""The NEWS_TRIGGER agent: recent launches, expansion and new stores, from ONE grounded search. Each event is a line of the search
answer and the page Google cites for that line. An event is a fact with a source, never a prediction: `is_buying_trigger` stays
False here (whether something is a buying trigger is a person's judgement)."""

import logging
import re
from dataclasses import dataclass
from datetime import date, timedelta

from django.utils import timezone

from tradepilot_apps.common.models import AgentType, SourceType
from tradepilot_apps.common.normalizers import normalize_domain
from tradepilot_apps.companies.models import Company
from tradepilot_apps.dictionary.models import FieldDefinition
from tradepilot_apps.events.models import BusinessEvent, EventType
from tradepilot_apps.evidence.models import EvidenceClaim
from tradepilot_apps.research.agents.common import ClaimWriter, known_domain, open_gap
from tradepilot_apps.research.agents.identity import spaceless
from tradepilot_apps.research.agents.search_profile import ProfileQuestion, Slot, find_profile
from tradepilot_apps.research.models import GapReason
from tradepilot_apps.research.providers.base import Citation, GroundedAnswer
from tradepilot_apps.research.providers.public_facts import PublicCompanyFacts, public_facts
from tradepilot_apps.research.services.suggestion_source import EVENT_DAYS, UNDATED_DAYS
from tradepilot_apps.research.services.handlers import GroundedBudgetExhausted, StepContext, StepHandler, StepResult, register

logger = logging.getLogger(__name__)

F_LAUNCHES = "events.recent_product_launches"
F_EXPANSION = "events.recent_expansion"
F_TRIGGER = "events.buying_trigger"
F_TRIGGER_EVIDENCE = "events.evidence_of_buying_trigger"
FIELD_OF = {EventType.PRODUCT_LAUNCH: F_LAUNCHES, EventType.EXPANSION: F_EXPANSION, EventType.NEW_STORES: F_EXPANSION}
PREFIXES = {"launch": EventType.PRODUCT_LAUNCH, "expansion": EventType.EXPANSION, "new stores": EventType.NEW_STORES}
MAX_EVENTS = 8
MAX_AGE = timedelta(days=3 * 365)
ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
YEAR = re.compile(r"\b(19|20)\d{2}\b")


@dataclass(frozen=True)
class NewsItem:
    event_type: str
    title: str
    event_date: date | None
    line: str
    citation: Citation


def window_words(days: int | None, default: str) -> str:
    """The time window as words for a prompt ('90 days', '12 months'); `default` when the run has no criteria."""
    if days is None:
        return default
    return f"{days} days" if days < 180 else f"{round(days / 30.4)} months"


def build_news_prompt(facts: PublicCompanyFacts, window: str = "12 months") -> str:
    """A plain question first, the format after. Real tests (2026-11-24): the same request worded as 'Reply with ONE short line in
    the form ...' made the model answer without searching 3 times out of 3; worded as a question it searched every time."""
    return (
        f"What product launches, expansions or new stores has {facts.as_subject()} announced in the last {window}? "
        "Answer as a bulleted list, one bullet per item. Start each bullet with `Launch:`, `Expansion:` or `New stores:`, then a "
        "short headline that contains the company's name. Add the date at the end as YYYY-MM-DD only if you know the exact day."
    )


def build_news_retry_prompt(facts: PublicCompanyFacts) -> str:
    return (
        f"What news has been published about {facts.as_subject()} (product launches, expansion, new stores)? Answer as a bulleted list; "
        "start each bullet with `Launch:`, `Expansion:` or `New stores:`, then a short headline that contains the company's name."
    )


def _date_in(line: str, today: date, max_age: timedelta = MAX_AGE) -> tuple[date | None, str]:
    """The exact day at the end of a line when it is a real day, not in the future and not older than `max_age` (three years)."""
    match = ISO_DATE.search(line)
    if match is None:
        return None, line
    rest = re.sub(r"[\s(\[]*" + re.escape(match.group(0)) + r"[\s)\]]*", " ", line).strip()
    try:
        day = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None, rest
    return (day if today - max_age <= day <= today else None), rest


def parse_news(answer: GroundedAnswer, company_name: str, today: date | None = None, prefixes: dict | None = None,
               require_year: bool = False, refusals: tuple[str, ...] = (), max_age: timedelta = MAX_AGE) -> list[NewsItem]:
    """One item per answer line that starts with a known kind, names the company and is tied by Google to a cited page.
    `require_year`: the line must hold a year from the last three years to next year (a real entry says when; a statement that
    the company does NOT attend has none). `refusals`: words that mark a line as saying the opposite of what the kind means."""
    today = today or timezone.now().date()
    core = spaceless(" ".join(company_name.split()[:2]))
    found: list[NewsItem] = []
    seen: set[tuple[str, str]] = set()
    for support in answer.supports:
        for raw in support.text.splitlines():
            line = raw.strip(" \t*-•")
            kind_text, separator, rest = line.partition(":")
            event_type = (prefixes or PREFIXES).get(kind_text.strip().casefold())
            citation = next((answer.citations[i] for i in support.citations if i < len(answer.citations)), None)
            if not separator or event_type is None or citation is None or len(core) < 3 or core not in spaceless(rest):
                continue
            if require_year and not any((today - max_age).year <= int(found_year.group(0)) <= today.year + 1 for found_year in YEAR.finditer(rest)):
                continue
            if any(word in rest.casefold() for word in refusals):
                continue
            day, title = _date_in(rest.strip(), today, max_age)
            title = re.sub(r"\s+", " ", title).strip(" .,;-")[:255]
            key = (event_type, spaceless(title))
            if len(spaceless(title).replace(spaceless(company_name), "").replace(core, "")) < 6 or key in seen:
                continue
            seen.add(key)
            found.append(NewsItem(event_type, title, day, line, citation))
    return found[:MAX_EVENTS]


def _number(value: str) -> str | None:
    """The first whole number in the text, as digits (a minimum order of '1,000 units' becomes '1000')."""
    match = re.search(r"\d[\d,]*", value)
    return match.group().replace(",", "") if match else None


BUYING_QUESTION = ProfileQuestion(
    label="news.find_buying_signals",
    prompt=lambda facts: (
        f"What public information shows when and why {facts.as_subject()} might buy products or change suppliers? Search for recent "
        "announcements, its wholesale or trade terms and statements about its challenges. Answer as a bulleted list; start each bullet with "
        "`Buying trigger:` (a recent event that could lead to buying, one short sentence), `Timing:` (a launch date or season it is "
        "preparing for), `Challenge:` (a business problem it has said it faces), `Minimum order:` (its wholesale minimum order quantity, as a "
        "number), `Order size:` (a typical order size or value), `Private label:` (whether it sells private label products) or `OEM:` "
        "(whether it uses contract manufacturers). Leave a bullet out when nothing is public."
    ),
    slots=(Slot("buying trigger", "events.buying_trigger", max_words=30), Slot("timing", "opportunity.urgency_buying_timing", max_words=25),
           Slot("challenge", "opportunity.key_customer_pain_point", max_words=30), Slot("minimum order", "opportunity.expected_moq", max_words=6, transform=_number),
           Slot("order size", "opportunity.estimated_order_size", max_words=15), Slot("private label", "opportunity.private_label_opportunity", max_words=25),
           Slot("oem", "opportunity.oem_opportunity", max_words=25)),
)


F_TIMING = "opportunity.urgency_buying_timing"
F_PAIN = "opportunity.key_customer_pain_point"
STATED = (("Buying window", F_TIMING), ("Challenge", F_PAIN))  # what the company's own public statements already hold, in this order
YEARS = re.compile(r"\b(?:19|20)\d{2}\b")


def _event_proof(company, event: BusinessEvent):
    return (EvidenceClaim.visible(include_restricted=False).filter(company=company, pk__in=event.evidence_claims.values("pk"),
                                                                   source__isnull=False).order_by("claim_id").first())


def trigger_from_events(company, definition, writer: ClaimWriter) -> None:
    """A buying trigger worked out from what is already stored, when nothing else has filled the field (owner request, 2026-12-18):
    INFERRED, citing the page the evidence came from. Looked at in order: (1) a recent launch or expansion, (2) a trade fair that is not
    over (a title that names only earlier years does not count), (3) the buying window the company stated, (4) the challenge it stated.
    No search and no model, so the same stored data gives the same answer. A searched statement or a person's entry is never replaced;
    a later run's searched statement replaces this."""
    if definition is None or F_TRIGGER in writer.keys_stored:
        return
    held = EvidenceClaim.objects.filter(company=company, field_definition__field_key=F_TRIGGER, superseded_by__isnull=True, value__isnull=False)
    if held.exists():
        return
    today = timezone.localdate()
    found_since = timezone.now() - timedelta(days=UNDATED_DAYS)
    recent = [event for event in BusinessEvent.objects.filter(company=company, event_type__in=set(FIELD_OF)) if (
        today - timedelta(days=EVENT_DAYS) <= event.event_date <= today if event.event_date else event.created_at >= found_since)]
    recent.sort(key=lambda event: (event.event_date or event.created_at.date(), event.pk), reverse=True)
    for event in recent:
        proof = _event_proof(company, event)
        if proof is None:
            continue
        kind = "launch" if FIELD_OF[event.event_type] == F_LAUNCHES else "expansion"
        writer.claim_inferred(definition, F_TRIGGER, f"Recent {kind}: {event.title}"[:255], proof.source, proof.source_type,
                              proof.supporting_evidence)
        return
    fairs = [event for event in BusinessEvent.objects.filter(company=company, event_type=EventType.TRADE_FAIR) if (
        event.event_date >= today if event.event_date else (
            event.created_at >= found_since and max((int(year) for year in YEARS.findall(event.title)), default=today.year) >= today.year))]
    fairs.sort(key=lambda event: (event.created_at, event.pk), reverse=True)
    for event in fairs:
        proof = _event_proof(company, event)
        if proof is not None:
            writer.claim_inferred(definition, F_TRIGGER, f"Trade fair: {event.title}"[:255], proof.source, proof.source_type,
                                  proof.supporting_evidence)
            return
    for label, key in STATED:
        stated = (EvidenceClaim.visible(include_restricted=False).filter(
            company=company, field_definition__field_key=key, superseded_by__isnull=True, value__isnull=False, source__isnull=False)
            .order_by("-claim_id").first())
        if stated is not None and isinstance(stated.value, str) and stated.value.strip():
            writer.claim_inferred(definition, F_TRIGGER, f"{label}: {stated.value.strip()}"[:255], stated.source, stated.source_type,
                                  stated.supporting_evidence)
            return


class NewsEventsHandler(StepHandler):
    """One grounded search for events. `TradeFairHandler` is the same step with other words, fields and prompt."""

    agent_type = AgentType.NEWS_TRIGGER
    label = "news.find_events"
    prefixes = PREFIXES
    field_of = FIELD_OF
    event_fields = (F_LAUNCHES, F_EXPANSION)
    judgement_fields = (F_TRIGGER, F_TRIGGER_EVIDENCE)  # always left to a person
    require_year = False
    refusals: tuple[str, ...] = ()
    extra_questions: tuple[ProfileQuestion, ...] = (BUYING_QUESTION,)  # keyword searches for buying signals (not for the trade fair step)

    @staticmethod
    def prompt(facts: PublicCompanyFacts, window: str | None = None) -> str:
        return build_news_prompt(facts, window or "12 months")

    @staticmethod
    def retry_prompt(facts: PublicCompanyFacts, window: str | None = None) -> str:
        return build_news_retry_prompt(facts)

    def run(self, context: StepContext) -> StepResult:
        company = Company.objects.get(pk=context.company_id)
        definitions = {key: FieldDefinition.get_live(key) for key in (*self.event_fields, *self.judgement_fields)}
        writer = ClaimWriter(company, context.run, "")
        items: list[NewsItem] = []
        try:
            facts = public_facts(company)
            days = getattr(context.run, "criteria_recency_days", None)
            days = days if isinstance(days, int) else None  # set only by a run with criteria
            window = window_words(days, "") or None
            max_age = timedelta(days=days) if days else MAX_AGE
            answer = context.ask(self.prompt(facts, window), label=self.label, fields_asked=len(self.event_fields), retry_prompt=self.retry_prompt(facts, window))
            writer.extracted_by = f"gemini:{context.model or 'unknown'}"
            items = parse_news(answer, company.display_name, prefixes=self.prefixes, require_year=self.require_year, refusals=self.refusals, max_age=max_age) if answer.usable else []
            why = "The search found no dated or described event with a page of its own." if answer.usable else "The search returned no cited page."
        except GroundedBudgetExhausted:
            why = "No grounded search was left in this run."
        own = normalize_domain(known_domain(company) or "")
        known = {(event.event_type, spaceless(event.title)) for event in BusinessEvent.objects.filter(company=company)}
        created = 0
        for item in items:
            if (item.event_type, spaceless(item.title)) in known:
                continue
            kind = SourceType.OFFICIAL_COMPANY if own and normalize_domain(item.citation.domain) == own else SourceType.NEWS_PRESS
            key = self.field_of[item.event_type]
            claim = writer.claim_from_citation(definitions[key], key, item.title, item.citation, item.line, kind)
            if claim is None:
                continue
            event = BusinessEvent.objects.create(company=company, event_type=item.event_type, title=item.title, event_date=item.event_date)
            event.evidence_claims.add(claim)
            created += 1
        for question in self.extra_questions:
            find_profile(context, company, writer, question, known_domain(company))
        if F_TRIGGER in self.judgement_fields:  # the news step only, not the trade fair step
            trigger_from_events(company, definitions[F_TRIGGER], writer)
        for key in self.event_fields:
            if key not in writer.keys_stored:
                open_gap(company, definitions[key], GapReason.UNKNOWN, why, context.run)
        for key in self.judgement_fields:
            if key in writer.keys_stored:
                continue
            open_gap(company, definitions[key], GapReason.NEEDS_VERIFICATION,
                     "Whether an event is a buying trigger is a judgement for a person; the events found are listed, not scored.", context.run)
        logger.info("News step done: company_id=%s items=%s events_created=%s", company.pk, len(items), created)
        return StepResult(added_evidence=writer.stored > 0)


def register_news_events() -> None:
    register(NewsEventsHandler())
