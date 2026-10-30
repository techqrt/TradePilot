from django.db import models
from django.db.models import Q

from tradepilot_apps.common.models import ProviderCode, QueryOutcome, TimestampedModel


class ProviderCallLog(TimestampedModel):
    """One call to an outside provider. `request_summary` is redacted: never keys, never contact data."""

    call_id = models.BigAutoField(primary_key=True)
    provider_code = models.CharField(max_length=20, choices=ProviderCode.choices, verbose_name="Provider")
    research_question = models.ForeignKey(
        "research.ResearchQuestion", null=True, blank=True, on_delete=models.PROTECT, related_name="provider_calls",
        verbose_name="Research question",
    )
    endpoint_name = models.CharField(max_length=255, verbose_name="Endpoint name")
    status_code = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="HTTP status code")
    outcome = models.CharField(max_length=15, choices=QueryOutcome.choices, verbose_name="Outcome")
    duration_ms = models.PositiveIntegerField(verbose_name="Duration (ms)")
    request_summary = models.TextField(blank=True, default="", verbose_name="Request summary (redacted)")

    class Meta:
        db_table = "provider_call_log"
        ordering = ["-created_at", "-call_id"]
        indexes = [
            models.Index(fields=["provider_code", "created_at"], name="provider_call_provider_created"),
            models.Index(fields=["research_question"], name="provider_call_question"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(status_code__isnull=True) | Q(status_code__gte=100, status_code__lte=599),
                name="provider_call_status_code_range",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.provider_code} {self.endpoint_name} ({self.outcome})"
