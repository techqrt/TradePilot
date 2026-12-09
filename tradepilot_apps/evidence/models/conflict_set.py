from django.conf import settings
from django.db import models, transaction
from django.db.models import Count, Q
from django.utils import timezone

from tradepilot.constants import Constants
from tradepilot_apps.accounts.models import UserRole
from tradepilot_apps.common.exceptions import BusinessRuleError, ForbiddenError, NotFoundError
from tradepilot_apps.common.model_helpers import validated_filter, validated_named_filters, validated_ordering
from tradepilot_apps.common.models import ComplianceStatus, TimestampedModel

# Owner decision (S4 review): sales users can see conflicts but not decide them.
CONFLICT_DECIDER_ROLES = (UserRole.MANAGER, UserRole.ADMIN)


def _withhold_selected_claim(rows) -> None:
    from tradepilot_apps.evidence.models.evidence_claim import EvidenceClaim

    EvidenceClaim.withhold_restricted(rows, "selected_claim_id")


class ConflictStatus(models.TextChoices):
    OPEN = "OPEN"
    RESOLVED = "RESOLVED"
    ACCEPTED_AS_UNRESOLVED = "ACCEPTED_AS_UNRESOLVED"


class ConflictSet(TimestampedModel):
    """Competing claims about one field. Nothing is chosen silently: a person resolves it, with a note.
    Every competing claim stays visible afterwards."""

    conflict_id = models.BigAutoField(primary_key=True)
    company = models.ForeignKey("companies.Company", on_delete=models.PROTECT, related_name="conflict_sets", verbose_name="Company")
    field_definition = models.ForeignKey(
        "dictionary.FieldDefinition", on_delete=models.PROTECT, related_name="conflict_sets", verbose_name="Field"
    )
    status = models.CharField(max_length=25, choices=ConflictStatus.choices, default=ConflictStatus.OPEN, verbose_name="Status")
    selected_claim = models.ForeignKey(
        "evidence.EvidenceClaim", null=True, blank=True, on_delete=models.PROTECT, related_name="selected_in", verbose_name="Chosen claim"
    )
    resolution_note = models.TextField(blank=True, default="", verbose_name="Resolution note")
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="resolved_conflicts",
        verbose_name="Resolved by",
    )
    resolved_at = models.DateTimeField(null=True, blank=True, verbose_name="Resolved at")

    class Meta:
        db_table = "conflict_set"
        ordering = ["-created_at", "-conflict_id"]
        indexes = [models.Index(fields=["company", "status"], name="conflict_set_company_status")]
        constraints = [
            models.UniqueConstraint(
                fields=["company", "field_definition"], condition=Q(status="OPEN"), name="conflict_set_one_open_per_field"
            ),
            models.CheckConstraint(
                condition=~Q(status="OPEN") | (Q(selected_claim__isnull=True) & Q(resolved_by__isnull=True) & Q(resolved_at__isnull=True)),
                name="conflict_set_open_has_no_resolution",
            ),
            models.CheckConstraint(
                condition=~Q(status="RESOLVED") | (
                    Q(selected_claim__isnull=False) & Q(resolved_by__isnull=False) & Q(resolved_at__isnull=False) & ~Q(resolution_note="")
                ),
                name="conflict_set_resolved_needs_human",
            ),
            models.CheckConstraint(
                condition=~Q(status="ACCEPTED_AS_UNRESOLVED") | (
                    Q(resolved_by__isnull=False) & Q(resolved_at__isnull=False) & ~Q(resolution_note="")
                ),
                name="conflict_set_accepted_needs_human",
            ),
        ]

    FILTERABLE = {"company_id", "status", "field_definition__field_key"}

    def __str__(self) -> str:
        return f"Conflict {self.pk} ({self.status})"

    # ---- reads (conflicts of inactive companies are never returned; `claim_count` is added to every row) ----

    @staticmethod
    def _visible():
        public = ~Q(claims__source__compliance_status=ComplianceStatus.RESTRICTED)  # the claim list hides the others
        return ConflictSet.objects.filter(company__is_active=True).annotate(claim_count=Count("claims", filter=public))

    @staticmethod
    def get(conflict_id: int, values: list[str]) -> dict | None:
        row = ConflictSet._visible().filter(conflict_id=conflict_id).values(*values).first()
        _withhold_selected_claim(row)
        return row

    @staticmethod
    def get_all(
        values: list[str],
        ordering: str | None = None,
        filter_key: str = "",
        filter_value: str = "",
        named_filters: dict | None = None,
    ) -> list[dict]:
        filters = validated_filter(filter_key, filter_value, ConflictSet.FILTERABLE, ConflictSet)
        filters.update(validated_named_filters(named_filters, ConflictSet.FILTERABLE))
        rows = ConflictSet._visible().filter(**filters)
        result = list(rows.order_by(*validated_ordering(ConflictSet, ordering)).values(*values))
        _withhold_selected_claim(result)
        return result

    # ---- decisions: always a person, always with a note ----

    @staticmethod
    def resolve(conflict_id: int, selected_claim_id: int, resolved_by, note: str) -> "ConflictSet":
        return ConflictSet._decide(conflict_id, ConflictStatus.RESOLVED, resolved_by, note, selected_claim_id)

    @staticmethod
    def accept_as_unresolved(conflict_id: int, resolved_by, note: str) -> "ConflictSet":
        return ConflictSet._decide(conflict_id, ConflictStatus.ACCEPTED_AS_UNRESOLVED, resolved_by, note, None)

    @staticmethod
    def reopen(conflict_id: int, person, note: str) -> "ConflictSet":
        """Opens a decided conflict again. The decision it had is kept in `ConflictDecision`; no claim changes its value."""
        ConflictSet._check_decider(person, note)
        from tradepilot_apps.dictionary.models import FieldDefinition
        from tradepilot_apps.evidence.models.conflict_decision import ConflictDecision
        from tradepilot_apps.evidence.services.comparison import comparison_key
        from tradepilot_apps.evidence.services.profile_service import ProfileService, live_claims

        with transaction.atomic():
            conflict = ConflictSet.objects.select_for_update().select_related("company", "field_definition").filter(pk=conflict_id).first()
            if conflict is None:
                raise NotFoundError("Conflict not found")
            if conflict.status == ConflictStatus.OPEN:
                raise BusinessRuleError(Constants.conflict_still_open)
            key = conflict.field_definition.field_key
            if ConflictSet.objects.filter(company=conflict.company, field_definition__field_key=key, pk__gt=conflict.pk).exists():
                raise BusinessRuleError(Constants.conflict_not_latest)
            ConflictDecision.objects.create(
                conflict=conflict, outcome=conflict.status, selected_claim=conflict.selected_claim,
                resolution_note=conflict.resolution_note, resolved_by=conflict.resolved_by, resolved_at=conflict.resolved_at,
                reopened_by=person, reopen_note=note.strip(),
            )
            conflict.status = ConflictStatus.OPEN
            conflict.selected_claim, conflict.resolved_by, conflict.resolved_at, conflict.resolution_note = None, None, None, ""
            conflict.save()
            claims = [claim for claim in live_claims(conflict.company, key) if claim.value is not None]
            if len({comparison_key(claim.value) for claim in claims}) < 2:
                raise BusinessRuleError(Constants.conflict_no_disagreement)  # rolls everything above back
            for claim in claims:
                if claim.conflict_set_id != conflict.pk:  # agreed with the winner after the decision
                    claim.conflict_set = conflict
                    claim.save()
            ProfileService.refresh(conflict.company, FieldDefinition.get_live(key) or conflict.field_definition)
            return conflict

    @staticmethod
    def _check_decider(person, note: str) -> None:
        if not (person and person.is_active):
            raise ForbiddenError("Only a signed-in person can decide a conflict")
        if person.role not in CONFLICT_DECIDER_ROLES:
            raise ForbiddenError("Only a manager or an admin can decide a conflict")
        if not (note or "").strip():
            raise BusinessRuleError("A conflict needs a resolution note")

    @staticmethod
    def _decide(conflict_id: int, status: str, person, note: str, selected_claim_id: int | None) -> "ConflictSet":
        ConflictSet._check_decider(person, note)
        with transaction.atomic():
            conflict = ConflictSet.objects.select_for_update().select_related("company", "field_definition").filter(pk=conflict_id).first()
            if conflict is None:
                raise NotFoundError("Conflict not found")
            if conflict.status != ConflictStatus.OPEN:
                raise BusinessRuleError("This conflict has already been decided")
            if selected_claim_id is not None:
                chosen = conflict.claims.filter(pk=selected_claim_id).first()
                if chosen is None:
                    raise BusinessRuleError("The chosen claim must be one of the conflict's own claims")
                conflict.selected_claim = chosen
            conflict.status = status
            conflict.resolution_note = note.strip()
            conflict.resolved_by = person
            conflict.resolved_at = timezone.now()
            conflict.save()
            from tradepilot_apps.evidence.services.profile_service import ProfileService

            ProfileService.refresh(conflict.company, conflict.field_definition)
            from tradepilot_apps.notes_actions.models import ActionSuggestion
            from tradepilot_apps.research.services.suggestion_source import conflict_key

            ActionSuggestion.close_waiting(conflict.company_id, conflict_key(conflict.pk), person, "The conflict was decided")
            return conflict
