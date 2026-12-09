from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models import Q
from django.utils import timezone

from tradepilot.constants import Constants
from tradepilot_apps.common.exceptions import BusinessRuleError, NotFoundError
from tradepilot_apps.common.model_helpers import validated_filter, validated_named_filters, validated_ordering
from tradepilot_apps.common.models import TimestampedModel


class GapReason(models.TextChoices):
    UNKNOWN = "UNKNOWN"
    AMBIGUOUS = "AMBIGUOUS"
    RESTRICTED = "RESTRICTED"
    CONFLICTING = "CONFLICTING"
    UNAVAILABLE = "UNAVAILABLE"
    BELOW_THRESHOLD = "BELOW_THRESHOLD"
    NEEDS_VERIFICATION = "NEEDS_VERIFICATION"


class GapStatus(models.TextChoices):
    OPEN = "OPEN"
    RESOLVED = "RESOLVED"
    WONT_RESOLVE = "WONT_RESOLVE"


class ResearchGap(TimestampedModel):
    """The Research Gap List: what is still unknown about a company and why. Unavailable, ambiguous, rate-limited
    and restricted results become gaps, never invented facts."""

    gap_id = models.BigAutoField(primary_key=True)
    company = models.ForeignKey("companies.Company", on_delete=models.PROTECT, related_name="research_gaps", verbose_name="Company")
    field_definition = models.ForeignKey(
        "dictionary.FieldDefinition", null=True, blank=True, on_delete=models.PROTECT, related_name="research_gaps", verbose_name="Field"
    )
    description = models.TextField(verbose_name="Description")
    reason = models.CharField(max_length=20, choices=GapReason.choices, verbose_name="Reason")
    recommended_research = models.TextField(blank=True, default="", verbose_name="Recommended research")
    status = models.CharField(max_length=15, choices=GapStatus.choices, default=GapStatus.OPEN, verbose_name="Status")
    run = models.ForeignKey(
        "research.ResearchRun", null=True, blank=True, on_delete=models.PROTECT, related_name="gaps", verbose_name="Run"
    )
    resolved_by_claim = models.ForeignKey(
        "evidence.EvidenceClaim", null=True, blank=True, on_delete=models.PROTECT, related_name="resolved_gaps",
        verbose_name="Resolved by claim",
    )
    # The last decision a person made on this gap (closed, set aside, or reopened). Empty when research or the system moved it.
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, editable=False, on_delete=models.PROTECT, related_name="decided_gaps",
        verbose_name="Decided by",
    )
    decided_at = models.DateTimeField(null=True, blank=True, editable=False, verbose_name="Decided at")
    decision_note = models.TextField(blank=True, default="", editable=False, verbose_name="Decision note")

    class Meta:
        db_table = "research_gap"
        ordering = ["-created_at", "-gap_id"]
        indexes = [
            models.Index(fields=["company", "status"], name="research_gap_company_status"),
            models.Index(fields=["run"], name="research_gap_run"),
        ]
        constraints = [
            # Two partial uniques because field_definition is nullable and NULLs are distinct (design lock L4).
            models.UniqueConstraint(
                fields=["company", "field_definition", "reason"],
                condition=Q(status="OPEN", field_definition__isnull=False),
                name="research_gap_one_open_per_field_reason",
            ),
            models.UniqueConstraint(
                fields=["company", "reason"],
                condition=Q(status="OPEN", field_definition__isnull=True),
                name="research_gap_one_open_general_per_reason",
            ),
            models.CheckConstraint(
                condition=Q(resolved_by_claim__isnull=True) | Q(status="RESOLVED"), name="research_gap_claim_only_when_resolved"
            ),
            models.CheckConstraint(
                condition=Q(decided_by__isnull=True, decided_at__isnull=True, decision_note="")
                | (Q(decided_by__isnull=False, decided_at__isnull=False) & ~Q(decision_note="")),
                name="research_gap_decision_is_complete",
            ),
        ]

    FILTERABLE = {"company_id", "status", "reason", "field_definition__field_key"}

    def __str__(self) -> str:
        return f"Gap {self.pk} ({self.reason}, {self.status})"

    @staticmethod
    def get_all(
        values: list[str],
        ordering: str | None = None,
        filter_key: str = "",
        filter_value: str = "",
        search_key: str = "",
        named_filters: dict | None = None,
    ) -> list[dict]:
        """The Research Gap List. Gaps of inactive companies are never returned."""
        filters = validated_filter(filter_key, filter_value, ResearchGap.FILTERABLE, ResearchGap)
        filters.update(validated_named_filters(named_filters, ResearchGap.FILTERABLE))
        gaps = ResearchGap.objects.filter(company__is_active=True, **filters)
        if search_key.strip():
            gaps = gaps.filter(description__icontains=search_key.strip())
        rows = list(gaps.order_by(*validated_ordering(ResearchGap, ordering)).values(*values))
        from tradepilot_apps.evidence.models import EvidenceClaim

        EvidenceClaim.withhold_restricted(rows, "resolved_by_claim_id")  # the claim list hides a RESTRICTED claim
        return rows

    @staticmethod
    def get(gap_id: int, values: list[str]) -> dict | None:
        row = ResearchGap.objects.filter(gap_id=gap_id, company__is_active=True).values(*values).first()
        from tradepilot_apps.evidence.models import EvidenceClaim

        EvidenceClaim.withhold_restricted(row, "resolved_by_claim_id")
        return row

    @staticmethod
    def decide(gap_id: int, status: str, person, note: str) -> "ResearchGap":
        """A person closes a gap (RESOLVED), sets it aside (WONT_RESOLVE) or opens it again, always with a reason.
        The caller has already checked that this person may edit the company."""
        from tradepilot_apps.notes_actions.models import ActionSuggestion
        from tradepilot_apps.research.services.suggestion_source import gap_key

        with transaction.atomic():
            gap = ResearchGap.objects.select_for_update().filter(pk=gap_id, company__is_active=True).first()
            if gap is None:
                raise NotFoundError(Constants.gap_not_found)
            if gap.status == status:
                raise BusinessRuleError(Constants.gap_already)
            if status == GapStatus.OPEN and ResearchGap.objects.filter(
                    company_id=gap.company_id, field_definition_id=gap.field_definition_id, reason=gap.reason,
                    status=GapStatus.OPEN).exists():
                raise BusinessRuleError(Constants.gap_open_exists)
            gap.status, gap.resolved_by_claim = status, None
            gap.decided_by, gap.decided_at, gap.decision_note = person, timezone.now(), note.strip()
            gap.save()
            if status != GapStatus.OPEN:
                ActionSuggestion.close_waiting(gap.company_id, gap_key(gap.field_definition_id, gap.reason), person, "The gap was closed")
        return gap

    def resolve_by_system(self, claim=None) -> None:
        """Research (a claim answers it) or a confirmed identity closes the gap: no person's decision is shown on it."""
        self.status, self.resolved_by_claim = GapStatus.RESOLVED, claim
        self.decided_by, self.decided_at, self.decision_note = None, None, ""
        self.save()

    def check_claim_matches(self) -> None:
        """The claim that closed a gap must be about the same company, and the same field if the gap names one."""
        claim = self.resolved_by_claim
        if claim is None:
            return
        if claim.company_id != self.company_id:
            raise BusinessRuleError("The claim that resolves a gap must belong to the same company")
        if self.field_definition_id is not None and claim.field_definition_id != self.field_definition_id:
            raise BusinessRuleError("The claim that resolves a gap must be about the same field")

    def clean(self) -> None:
        super().clean()
        try:
            self.check_claim_matches()
        except BusinessRuleError as error:
            raise ValidationError({"resolved_by_claim": error.message}) from error

    def save(self, *args, **kwargs) -> None:
        self.check_claim_matches()
        super().save(*args, **kwargs)
