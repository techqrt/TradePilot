from django.db import models
from django.db.models import Q

from tradepilot_apps.common.models import ProviderCode, QueryOutcome, SourceType, TimestampedModel
from tradepilot_apps.common.normalizers import blank_to_none


class SourceQuery(TimestampedModel):
    """One search against one source for one question. `selection_reason` is the audit trail for question-aware
    source selection: why this source, for this question. Not every source is asked for every company."""

    source_query_id = models.BigAutoField(primary_key=True)
    question = models.ForeignKey("research.ResearchQuestion", on_delete=models.PROTECT, related_name="source_queries", verbose_name="Question")
    source_type = models.CharField(max_length=25, choices=SourceType.choices, verbose_name="Source type")
    provider = models.CharField(max_length=20, choices=ProviderCode.choices, null=True, blank=True, verbose_name="Provider")
    selection_reason = models.TextField(verbose_name="Why this source")
    query_text = models.TextField(verbose_name="Query")
    outcome = models.CharField(max_length=15, choices=QueryOutcome.choices, default=QueryOutcome.PENDING, verbose_name="Outcome")
    result_count = models.PositiveIntegerField(default=0, verbose_name="Result count")
    error_code = models.CharField(max_length=100, null=True, blank=True, verbose_name="Error code")
    duration_ms = models.PositiveIntegerField(null=True, blank=True, verbose_name="Duration (ms)")
    executed_at = models.DateTimeField(null=True, blank=True, verbose_name="Executed at")

    class Meta:
        db_table = "source_query"
        ordering = ["question", "source_query_id"]
        indexes = [
            models.Index(fields=["question"], name="source_query_question"),
            models.Index(fields=["outcome"], name="source_query_outcome"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(outcome="PENDING") | Q(executed_at__isnull=False), name="source_query_executed_has_time"
            ),
        ]

    def __str__(self) -> str:
        return f"Query {self.pk} ({self.source_type}, {self.outcome})"

    def save(self, *args, **kwargs) -> None:
        self.error_code = blank_to_none(self.error_code)
        super().save(*args, **kwargs)
