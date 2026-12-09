from django.conf import settings
from django.db import models

from tradepilot_apps.common.models import TimestampedModel
from tradepilot_apps.evidence.models.conflict_set import ConflictStatus


class ConflictDecision(TimestampedModel):
    """An earlier decision on a conflict that was reopened: what had been decided, and who reopened it and why
    (`created_at` is when). Written only by `ConflictSet.reopen`."""

    decision_id = models.BigAutoField(primary_key=True)
    conflict = models.ForeignKey("evidence.ConflictSet", on_delete=models.PROTECT, related_name="decisions", verbose_name="Conflict")
    outcome = models.CharField(max_length=25, choices=ConflictStatus.choices, verbose_name="Earlier outcome")
    selected_claim = models.ForeignKey(
        "evidence.EvidenceClaim", null=True, blank=True, on_delete=models.PROTECT, related_name="past_selections",
        verbose_name="Chosen claim",
    )
    resolution_note = models.TextField(verbose_name="Resolution note")
    resolved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="past_conflict_decisions",
                                    verbose_name="Resolved by")
    resolved_at = models.DateTimeField(verbose_name="Resolved at")
    reopened_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="reopened_conflicts",
                                    verbose_name="Reopened by")
    reopen_note = models.TextField(verbose_name="Why it was reopened")

    class Meta:
        db_table = "conflict_decision"
        ordering = ["created_at", "decision_id"]
        constraints = [
            models.CheckConstraint(condition=~models.Q(outcome="OPEN"), name="conflict_decision_was_decided"),
            models.CheckConstraint(condition=~models.Q(reopen_note=""), name="conflict_decision_reopen_has_reason"),
        ]

    def __str__(self) -> str:
        return f"Earlier decision {self.pk} of conflict {self.conflict_id}"

    @staticmethod
    def for_conflicts(conflict_ids: list[int]) -> dict[int, list[dict]]:
        """Earlier decisions by conflict, oldest first. A claim from a RESTRICTED source is not named."""
        from tradepilot_apps.evidence.models.evidence_claim import EvidenceClaim

        rows = list(ConflictDecision.objects.filter(conflict_id__in=conflict_ids).order_by("created_at", "decision_id").values(
            "conflict_id", "outcome", "selected_claim_id", "resolution_note", "resolved_by_id", "resolved_at",
            "reopened_by_id", "reopen_note", "created_at"))
        EvidenceClaim.withhold_restricted(rows, "selected_claim_id")
        grouped: dict[int, list[dict]] = {}
        for row in rows:
            grouped.setdefault(row["conflict_id"], []).append({
                "outcome": row["outcome"], "selectedClaimId": row["selected_claim_id"], "resolutionNote": row["resolution_note"],
                "resolvedById": row["resolved_by_id"], "resolvedAt": row["resolved_at"], "reopenedById": row["reopened_by_id"],
                "reopenNote": row["reopen_note"], "reopenedAt": row["created_at"],
            })
        return grouped
