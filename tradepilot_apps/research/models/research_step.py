from django.db import models
from django.db.models import F, Q

from tradepilot_apps.common.models import AgentType, TimestampedModel


class StepStatus(models.TextChoices):
    PENDING = "PENDING"  # waiting for the step before it
    READY = "READY"  # may be claimed by a worker
    RUNNING = "RUNNING"  # claimed; `locked_until` says until when
    DONE = "DONE"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"  # the run ended before it started


FINISHED_STEP_STATUSES = ("DONE", "FAILED", "SKIPPED")


class ResearchStep(TimestampedModel):
    """One unit of research work in a run, and the item the queue carries. Steps of a run go one after another
    (position 1, 2, ...); steps of different runs go side by side. A worker claims a READY step with a conditional update,
    so a message delivered twice does the work once. The row holds state only: a short failure code, never provider text."""

    step_id = models.BigAutoField(primary_key=True)
    run = models.ForeignKey("research.ResearchRun", on_delete=models.PROTECT, related_name="steps", verbose_name="Run")
    agent_type = models.CharField(max_length=20, choices=AgentType.choices, verbose_name="Agent")
    position = models.PositiveSmallIntegerField(verbose_name="Position in the run")
    status = models.CharField(max_length=10, choices=StepStatus.choices, default=StepStatus.PENDING, verbose_name="Status")
    attempts = models.PositiveSmallIntegerField(default=0, verbose_name="Attempts")
    enqueued_at = models.DateTimeField(null=True, blank=True, verbose_name="Enqueued at")
    locked_until = models.DateTimeField(null=True, blank=True, verbose_name="Locked until")
    started_at = models.DateTimeField(null=True, blank=True, verbose_name="Started at")
    finished_at = models.DateTimeField(null=True, blank=True, verbose_name="Finished at")
    queries_used = models.PositiveIntegerField(default=0, verbose_name="Queries used")
    added_evidence = models.BooleanField(default=False, verbose_name="Added evidence")
    failure_code = models.CharField(max_length=40, blank=True, default="", verbose_name="Failure code")

    class Meta:
        db_table = "research_step"
        ordering = ["run", "position"]
        indexes = [
            models.Index(fields=["status", "locked_until"], name="research_step_status_lock"),
            models.Index(fields=["status", "enqueued_at"], name="research_step_status_enq"),
        ]
        constraints = [
            models.UniqueConstraint(fields=["run", "position"], name="research_step_unique_position"),
            models.CheckConstraint(condition=Q(position__gte=1), name="research_step_position_positive"),
            models.CheckConstraint(
                condition=~Q(status="RUNNING") | Q(locked_until__isnull=False), name="research_step_running_has_lease"
            ),
            models.CheckConstraint(
                condition=~Q(status__in=list(FINISHED_STEP_STATUSES)) | Q(finished_at__isnull=False),
                name="research_step_finished_has_time",
            ),
            models.CheckConstraint(
                condition=Q(started_at__isnull=True) | Q(finished_at__isnull=True) | Q(finished_at__gte=F("started_at")),
                name="research_step_finish_after_start",
            ),
        ]

    def __str__(self) -> str:
        return f"Step {self.position} of run {self.run_id} ({self.agent_type}, {self.status})"
