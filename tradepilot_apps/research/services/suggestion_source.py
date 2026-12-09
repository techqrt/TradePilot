"""The first `SuggestionSource`: plain rules over what research and people already stored. No model, no network, no cost.

Three rules, each reading stored rows only and proposing, never deciding:
  1. an OPEN evidence conflict -> a research-gap suggestion that a manager must decide it (cites the conflicting claims);
  2. an OPEN research gap -> a research-gap suggestion naming what is missing (at most `MAX_GAPS`, most useful first);
  3. a TOP_OPPORTUNITY row of the newest run -> a next-action suggestion to prepare a pitch (cites the row's own evidence).

Nothing is stored here: `SuggestionIntake` applies the identity gate (a recommendation for an unconfirmed company becomes a
research gap), the dedupe and the INFERRED status. Every text is built from stored values; nothing is made up."""

from tradepilot_apps.companies.models import Company
from tradepilot_apps.evidence.models import ConflictSet, ConflictStatus, EvidenceClaim
from tradepilot_apps.notes_actions.models.action_suggestion import SuggestionType
from tradepilot_apps.notes_actions.services.suggestion_source import SuggestionDraft, SuggestionSource
from tradepilot_apps.research.models import GapReason, GapStatus, ResearchGap
from tradepilot_apps.scoring.models import OpportunityKind, ProductOpportunity

SOURCE_NAME = "rules:research-v1"
MAX_GAPS = 5
MAX_OPPORTUNITIES = 3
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
        return [*self._conflicts(company_id), *self._gaps(company_id), *self._opportunities(company_id)]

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
            subject = gap.field_definition.label if gap.field_definition_id else "the company"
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
                dedupe_key=f"rules:opportunity:{row.product_opportunity_id}", generated_by=SOURCE_NAME, priority_hint="MEDIUM",
                research_run_id=row.research_run_id,
            ))
        return drafts
