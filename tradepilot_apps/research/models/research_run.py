from django.conf import settings
from django.db import models
from django.db.models import F, Q

from tradepilot_apps.common.model_helpers import validated_filter, validated_named_filters, validated_ordering
from tradepilot_apps.common.models import TimestampedModel


class RunStatus(models.TextChoices):
    PLANNED = "PLANNED"
    RUNNING = "RUNNING"
    STOPPED_THRESHOLDS_MET = "STOPPED_THRESHOLDS_MET"
    STOPPED_BUDGET = "STOPPED_BUDGET"
    STOPPED_NO_PROGRESS = "STOPPED_NO_PROGRESS"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


ACTIVE_STATUSES = ("PLANNED", "RUNNING")
FINISHED_STATUSES = ("STOPPED_THRESHOLDS_MET", "STOPPED_BUDGET", "STOPPED_NO_PROGRESS", "FAILED", "CANCELLED")


class RunLane(models.TextChoices):
    """Which queue a run's steps use, so bulk re-runs never starve a company a person just created."""

    INTERACTIVE = "INTERACTIVE"
    BULK = "BULK"


QUEUE_FOR_LANE = {RunLane.INTERACTIVE: "research_interactive", RunLane.BULK: "research_bulk"}


class ResearchRun(TimestampedModel):
    """One research pass on a company. The query budget is stored and checked in the database, so a run cannot
    search indefinitely. The orchestrator that creates runs is a later phase."""

    run_id = models.BigAutoField(primary_key=True)
    company = models.ForeignKey("companies.Company", on_delete=models.PROTECT, related_name="research_runs", verbose_name="Company")
    objective = models.TextField(verbose_name="Objective")
    status = models.CharField(max_length=30, choices=RunStatus.choices, default=RunStatus.PLANNED, verbose_name="Status")
    stop_reason = models.CharField(max_length=255, null=True, blank=True, verbose_name="Stop reason")
    identity_confidence_at_start = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="Identity confidence at start")
    identity_confidence_at_end = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="Identity confidence at end")
    # No default: the budget comes from MAX_SOURCE_QUERIES_PER_RUN, which the brief leaves undefined.
    max_source_queries = models.PositiveIntegerField(verbose_name="Maximum source queries")
    queries_used = models.PositiveIntegerField(default=0, verbose_name="Queries used")
    # The paid calls (Google Search grounding) have their own, smaller budget inside the total one.
    max_grounded_queries = models.PositiveIntegerField(default=4, verbose_name="Maximum grounded searches")
    grounded_queries_used = models.PositiveIntegerField(default=0, verbose_name="Grounded searches used")
    # A person's reason for letting the run go on although the identity is below the threshold (kept on record).
    identity_override_reason = models.TextField(null=True, blank=True, verbose_name="Identity override reason")
    # A copy of the criteria the run used (all null for a run without criteria): editing the saved set later changes nothing here.
    criteria = models.ForeignKey(
        "research.ResearchCriteria", on_delete=models.PROTECT, null=True, blank=True, related_name="runs", verbose_name="Criteria"
    )
    criteria_questions = models.JSONField(null=True, blank=True, verbose_name="Questions")
    criteria_depth = models.CharField(max_length=20, null=True, blank=True, verbose_name="Depth")
    criteria_evidence_threshold = models.CharField(max_length=25, null=True, blank=True, verbose_name="Evidence threshold")
    criteria_recency_days = models.PositiveIntegerField(null=True, blank=True, verbose_name="Recency (days)")
    criteria_sources = models.JSONField(null=True, blank=True, verbose_name="Sources")
    lane = models.CharField(max_length=12, choices=RunLane.choices, default=RunLane.INTERACTIVE, verbose_name="Lane")
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="research_runs", verbose_name="Requested by"
    )
    started_at = models.DateTimeField(null=True, blank=True, verbose_name="Started at")
    finished_at = models.DateTimeField(null=True, blank=True, verbose_name="Finished at")

    class Meta:
        db_table = "research_run"
        ordering = ["-created_at", "-run_id"]
        indexes = [
            models.Index(fields=["company", "created_at"], name="research_run_company_created"),
            models.Index(fields=["status"], name="research_run_status"),
        ]
        constraints = [
            # A company is never researched twice at once, even if two requests arrive together.
            models.UniqueConstraint(fields=["company"], condition=Q(status__in=list(ACTIVE_STATUSES)), name="research_run_one_active_per_company"),
            models.CheckConstraint(condition=Q(max_source_queries__gte=1), name="research_run_budget_positive"),
            models.CheckConstraint(condition=Q(queries_used__lte=F("max_source_queries")), name="research_run_within_budget"),
            models.CheckConstraint(condition=Q(grounded_queries_used__lte=F("max_grounded_queries")), name="research_run_grounded_within_budget"),
            models.CheckConstraint(condition=Q(grounded_queries_used__lte=F("queries_used")), name="research_run_grounded_part_of_total"),
            models.CheckConstraint(
                condition=Q(started_at__isnull=True) | Q(finished_at__isnull=True) | Q(finished_at__gte=F("started_at")),
                name="research_run_finish_after_start",
            ),
            models.CheckConstraint(
                condition=~Q(status__in=list(FINISHED_STATUSES)) | Q(finished_at__isnull=False),
                name="research_run_stopped_has_finish",
            ),
            models.CheckConstraint(
                condition=Q(identity_confidence_at_start__isnull=True) | Q(identity_confidence_at_start__lte=100),
                name="research_run_start_confidence_range",
            ),
            models.CheckConstraint(
                condition=Q(identity_confidence_at_end__isnull=True) | Q(identity_confidence_at_end__lte=100),
                name="research_run_end_confidence_range",
            ),
        ]

    FILTERABLE = {"company_id", "status", "lane", "requested_by_id"}

    @staticmethod
    def get(run_id: int, values: list[str]) -> dict | None:
        """One run as a row. A run of a deactivated company is not returned."""
        return ResearchRun.objects.filter(run_id=run_id, company__is_active=True).values(*values).first()

    @staticmethod
    def get_all(
        values: list[str],
        ordering: str | None = None,
        filter_key: str = "",
        filter_value: str = "",
        named_filters: dict | None = None,
        search_key: str = "",
        from_date=None,
        to_date=None,
    ) -> list[dict]:
        """The run list, newest first. Runs of inactive companies are never returned. `search_key` looks at the company
        name; the dates at when the run was asked for."""
        filters = validated_filter(filter_key, filter_value, ResearchRun.FILTERABLE, ResearchRun)
        filters.update(validated_named_filters(named_filters, ResearchRun.FILTERABLE))
        runs = ResearchRun.objects.filter(company__is_active=True, **filters)
        if search_key.strip():
            runs = runs.filter(company__display_name__icontains=search_key.strip())
        if from_date:
            runs = runs.filter(created_at__gte=from_date)
        if to_date:
            runs = runs.filter(created_at__lte=to_date)
        return list(runs.order_by(*validated_ordering(ResearchRun, ordering)).values(*values))

    def __str__(self) -> str:
        return f"Run {self.pk} ({self.status})"
