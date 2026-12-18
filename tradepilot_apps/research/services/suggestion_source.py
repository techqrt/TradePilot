"""The first `SuggestionSource`: plain rules over what research and people already stored. No model, no network, no cost.

Six rules, each reading stored rows only and proposing, never deciding:
  1. an OPEN evidence conflict -> a research-gap suggestion that a manager must decide it (cites the conflicting claims);
  2. an OPEN research gap -> a research-gap suggestion naming what is missing (at most `MAX_GAPS`, most useful first);
  3. a TOP_OPPORTUNITY row of the newest run -> a next-action suggestion to prepare a pitch (cites the row's own evidence);
  4. a recent company event (launch, expansion, ...) -> a timing suggestion to reach out now (at most `MAX_EVENTS`);
  5. the current researched buying trigger -> a timing suggestion, with the researched urgency as its window;
  6. a trade fair that is not over -> an approach suggestion to meet them there (at most `MAX_FAIRS`).

Nothing is stored here: `SuggestionIntake` applies the identity gate (a recommendation for an unconfirmed company becomes a
research gap), the dedupe and the INFERRED status. Every text is built from stored values; nothing is made up."""

from datetime import timedelta

from django.utils import timezone

from tradepilot_apps.common.models import VerificationStatus
from tradepilot_apps.common.normalizers import normalize_name
from tradepilot_apps.companies.models import Company
from tradepilot_apps.events.models import BusinessEvent, EventType
from tradepilot_apps.evidence.models import ConflictSet, ConflictStatus, EvidenceClaim
from tradepilot_apps.notes_actions.models.action_suggestion import SuggestionType
from tradepilot_apps.notes_actions.services.suggestion_source import SuggestionDraft, SuggestionSource
from tradepilot_apps.research.models import GapReason, GapStatus, ResearchGap
from tradepilot_apps.scoring.models import OpportunityKind, ProductOpportunity

SOURCE_NAME = "rules:research-v1"
MAX_GAPS = 5
MAX_OPPORTUNITIES = 3
MAX_EVENTS = 3
MAX_FAIRS = 2
EVENT_DAYS = 90  # a dated event counts this long
UNDATED_DAYS = 30  # an event without a date counts this long after research found it
URGENT_DAYS = 30  # a dated event this fresh is HIGH priority
TIMING_EVENTS = tuple(kind for kind in EventType.values if kind not in (EventType.TRADE_FAIR, EventType.OTHER))
F_BUYING_TRIGGER = "events.buying_trigger"
F_URGENCY = "opportunity.urgency_buying_timing"
# What a person can do something about first. RESTRICTED (not allowed to research) and CONFLICTING (rule 1) are left out.
GAP_ORDER = (GapReason.NEEDS_VERIFICATION, GapReason.BELOW_THRESHOLD, GapReason.AMBIGUOUS, GapReason.UNAVAILABLE, GapReason.UNKNOWN)


def gap_key(field_definition_id: int | None, reason: str) -> str:
    return f"rules:gap:{field_definition_id or 0}:{reason}"


def conflict_key(conflict_id: int) -> str:
    return f"rules:conflict:{conflict_id}"


class ResearchSuggestionSource(SuggestionSource):
    @property
    def name(self) -> str:
        return SOURCE_NAME

    def suggest(self, company_id: int) -> list[SuggestionDraft]:
        if not Company.objects.filter(pk=company_id, is_active=True).exists():
            return []
        return [*self._conflicts(company_id), *self._gaps(company_id), *self._opportunities(company_id),
                *self._events(company_id), *self._buying_trigger(company_id), *self._trade_fairs(company_id)]

    @staticmethod
    def _visible_claim_ids(company_id: int, **filters) -> tuple[int, ...]:
        claims = EvidenceClaim.visible(include_restricted=False).filter(company_id=company_id, **filters)
        return tuple(claims.order_by("claim_id").values_list("claim_id", flat=True))

    def _conflicts(self, company_id: int) -> list[SuggestionDraft]:
        drafts = []
        for conflict in ConflictSet.objects.filter(company_id=company_id, status=ConflictStatus.OPEN).select_related("field_definition").order_by("conflict_id"):
            label = conflict.field_definition.label
            drafts.append(SuggestionDraft(
                company_id=company_id, suggestion_type=SuggestionType.RESEARCH_GAP, title=f"Decide the conflict on {label}"[:255],
                rationale=f"Two or more sources disagree about {label}, and no one has decided which is right yet.",
                missing_information=f"A manager or admin must pick the right claim for {label}, or accept it as unresolved.",
                dedupe_key=conflict_key(conflict.conflict_id), generated_by=SOURCE_NAME, priority_hint="HIGH",
                evidence_claim_ids=self._visible_claim_ids(company_id, conflict_set=conflict),
            ))
        return drafts

    @staticmethod
    def _gaps(company_id: int) -> list[SuggestionDraft]:
        rank = {reason: position for position, reason in enumerate(GAP_ORDER)}
        gaps = [gap for gap in ResearchGap.objects.filter(company_id=company_id, status=GapStatus.OPEN, reason__in=GAP_ORDER)
                .select_related("field_definition")]
        gaps.sort(key=lambda gap: (rank[gap.reason], gap.gap_id))
        drafts = []
        for gap in gaps[:MAX_GAPS]:
            subject = gap.field_definition.label if gap.field_definition_id else "the company's identity"
            missing = gap.description.strip()
            if gap.recommended_research.strip():
                missing += f" Suggested: {gap.recommended_research.strip()}"
            drafts.append(SuggestionDraft(
                company_id=company_id, suggestion_type=SuggestionType.RESEARCH_GAP, title=f"Research: {subject}"[:255],
                rationale=f"{subject} is still unknown ({gap.reason.replace('_', ' ').lower()}).", missing_information=missing,
                dedupe_key=gap_key(gap.field_definition_id, gap.reason), generated_by=SOURCE_NAME,
                priority_hint="MEDIUM" if gap.reason == GapReason.NEEDS_VERIFICATION else "LOW", research_run_id=gap.run_id,
            ))
        return drafts

    def _opportunities(self, company_id: int) -> list[SuggestionDraft]:
        rows = list(ProductOpportunity.objects.filter(company_id=company_id, opportunity_kind=OpportunityKind.TOP_OPPORTUNITY)
                    .order_by("-created_at", "-product_opportunity_id")[:MAX_OPPORTUNITIES * 3])
        if not rows:
            return []
        newest_run = rows[0].research_run_id
        drafts = []
        for row in sorted((r for r in rows if r.research_run_id == newest_run), key=lambda r: r.rank)[:MAX_OPPORTUNITIES]:
            claim_ids = tuple(row.evidence_claims.filter(company_id=company_id).exclude(source__compliance_status="RESTRICTED")
                              .order_by("claim_id").values_list("claim_id", flat=True))
            drafts.append(SuggestionDraft(
                company_id=company_id, suggestion_type=SuggestionType.NEXT_ACTION, title=f"Prepare a pitch: {row.title}"[:255],
                rationale=row.rationale, body=f"Tanshu opportunity ranked {row.rank}: {row.title}.", evidence_claim_ids=claim_ids,
                dedupe_key=f"rules:opportunity:{normalize_name(row.title)}"[:255], generated_by=SOURCE_NAME, priority_hint="MEDIUM",
                research_run_id=row.research_run_id,
            ))
        return drafts

    @staticmethod
    def _event_claim_ids(event: BusinessEvent) -> tuple[int, ...]:
        claims = EvidenceClaim.visible(include_restricted=False).filter(company_id=event.company_id, pk__in=event.evidence_claims.values("pk"))
        return tuple(claims.order_by("claim_id").values_list("claim_id", flat=True))

    def _events(self, company_id: int) -> list[SuggestionDraft]:
        today = timezone.localdate()
        found_since = timezone.now() - timedelta(days=UNDATED_DAYS)
        events = BusinessEvent.objects.filter(company_id=company_id, event_type__in=TIMING_EVENTS)
        recent = [event for event in events if (
            today - timedelta(days=EVENT_DAYS) <= event.event_date <= today if event.event_date else event.created_at >= found_since)]
        recent.sort(key=lambda event: (event.event_date or event.created_at.date(), event.event_id), reverse=True)
        drafts = []
        for event in recent:
            claim_ids = self._event_claim_ids(event)
            if not claim_ids:  # nothing a person may see backs it
                continue
            fresh = event.event_date is not None and event.event_date >= today - timedelta(days=URGENT_DAYS)
            when = f"on {event.event_date.isoformat()}" if event.event_date else "recently (no date given)"
            drafts.append(SuggestionDraft(
                company_id=company_id, suggestion_type=SuggestionType.TIMING, title=f"Good time to reach out: {event.title}"[:255],
                rationale=f"{EventType(event.event_type).label}: {event.title}, reported {when}. A change like this is often when they buy.",
                suggested_window="Next 30 days", evidence_claim_ids=claim_ids, dedupe_key=f"rules:event:{event.event_id}",
                generated_by=SOURCE_NAME, priority_hint="HIGH" if fresh else "MEDIUM",
            ))
            if len(drafts) == MAX_EVENTS:
                break
        return drafts

    @staticmethod
    def _current_claim(company_id: int, field_key: str) -> EvidenceClaim | None:
        """The current researched value of a single field: from a source, not restricted, not waiting in a conflict."""
        return (EvidenceClaim.visible(include_restricted=False)
                .filter(company_id=company_id, field_definition__field_key=field_key, superseded_by__isnull=True,
                        conflict_set__isnull=True, source__isnull=False, value__isnull=False)
                .order_by("-created_at", "-claim_id").first())

    def _buying_trigger(self, company_id: int) -> list[SuggestionDraft]:
        trigger = self._current_claim(company_id, F_BUYING_TRIGGER)
        # an INFERRED trigger is a launch or expansion our rule read; the event already has its own suggestion
        if trigger is None or not str(trigger.value).strip() or trigger.verification_status == VerificationStatus.INFERRED:
            return []
        urgency = self._current_claim(company_id, F_URGENCY)
        window = str(urgency.value).strip()[:255] if urgency is not None and str(urgency.value).strip() else None
        value = str(trigger.value).strip()
        return [SuggestionDraft(
            company_id=company_id, suggestion_type=SuggestionType.TIMING, title=f"Buying trigger: {value}"[:255],
            rationale=f"Research found a buying trigger: {value}.", suggested_window=window,
            evidence_claim_ids=tuple(sorted({trigger.pk, *([urgency.pk] if window else [])})),
            dedupe_key=f"rules:trigger:{trigger.pk}", generated_by=SOURCE_NAME, priority_hint="HIGH",
        )]

    def _trade_fairs(self, company_id: int) -> list[SuggestionDraft]:
        today = timezone.localdate()
        fairs = BusinessEvent.objects.filter(company_id=company_id, event_type=EventType.TRADE_FAIR).exclude(event_date__lt=today)
        drafts = []
        for fair in fairs.order_by("-created_at", "-event_id"):
            claim_ids = self._event_claim_ids(fair)
            if not claim_ids:
                continue
            drafts.append(SuggestionDraft(
                company_id=company_id, suggestion_type=SuggestionType.APPROACH, title=f"Meet them at {fair.title}"[:255],
                rationale=f"Research found that they take part in {fair.title}. Meeting in person there is a way in.",
                suggested_window=fair.event_date.isoformat() if fair.event_date else None, evidence_claim_ids=claim_ids,
                dedupe_key=f"rules:fair:{fair.event_id}", generated_by=SOURCE_NAME, priority_hint="MEDIUM",
            ))
            if len(drafts) == MAX_FAIRS:
                break
        return drafts
