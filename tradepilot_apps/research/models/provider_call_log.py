from django.db import models
from django.db.models import Q

from tradepilot_apps.common.models import ProviderCode, QueryOutcome, TimestampedModel


class CallKind(models.TextChoices):
    SEARCH = "SEARCH"  # a grounded Google search (paid per search)
    TEXT = "TEXT"  # a plain model call (tokens only)
    FETCH = "FETCH"  # a web page read (free)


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
    # Cost tracking (R3): which run, step and prompt a call belongs to, and what it used and cost.
    run = models.ForeignKey("research.ResearchRun", null=True, blank=True, on_delete=models.PROTECT, related_name="provider_calls", verbose_name="Run")
    step = models.ForeignKey("research.ResearchStep", null=True, blank=True, on_delete=models.PROTECT, related_name="provider_calls", verbose_name="Step")
    kind = models.CharField(max_length=10, choices=CallKind.choices, blank=True, default="", verbose_name="Kind of call")
    prompt_label = models.CharField(max_length=60, blank=True, default="", verbose_name="Prompt label")
    tokens_in = models.PositiveIntegerField(null=True, blank=True, verbose_name="Input tokens")
    tokens_out = models.PositiveIntegerField(null=True, blank=True, verbose_name="Output tokens")
    searches = models.PositiveSmallIntegerField(default=0, verbose_name="Grounded searches run")
    cost_micros = models.PositiveBigIntegerField(default=0, verbose_name="Estimated cost (micro-dollars)")
    is_priced = models.BooleanField(default=False, verbose_name="Price known")

    class Meta:
        db_table = "provider_call_log"
        ordering = ["-created_at", "-call_id"]
        indexes = [
            models.Index(fields=["provider_code", "created_at"], name="provider_call_provider_created"),
            models.Index(fields=["research_question"], name="provider_call_question"),
            models.Index(fields=["run"], name="provider_call_run"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(status_code__isnull=True) | Q(status_code__gte=100, status_code__lte=599),
                name="provider_call_status_code_range",
            ),
            # A cost is only ever recorded for a model whose price is known.
            models.CheckConstraint(condition=Q(cost_micros=0) | Q(is_priced=True), name="provider_call_cost_needs_a_price"),
        ]

    def __str__(self) -> str:
        return f"{self.provider_code} {self.endpoint_name} ({self.outcome})"
