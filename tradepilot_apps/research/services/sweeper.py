import logging
from dataclasses import asdict, dataclass
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from tradepilot.config import configurations
from tradepilot_apps.research.models import ACTIVE_STATUSES, ResearchRun, ResearchStep, RunStatus, StepStatus
from tradepilot_apps.research.services.queue import enqueue_step
from tradepilot_apps.research.services.runs import ResearchRuns

logger = logging.getLogger(__name__)

# A READY step whose message was sent longer ago than this is sent again. Longer than the longest retry wait, so a message
# that is merely waiting for its retry time is not sent twice; a lost one is found within about twenty minutes.
RESEND_AFTER_SECONDS = 1200


@dataclass(frozen=True)
class SweepResult:
    expired_back_to_ready: int = 0
    expired_failed: int = 0
    resent: int = 0
    runs_moved_on: int = 0

    def as_dict(self) -> dict:
        return asdict(self)


class Sweeper:
    """Repairs what a crash, a lost message or a broker outage left behind. Run every minute by Celery beat; safe to run
    at any time and from several places at once, because every change is a conditional update."""

    def sweep(self) -> SweepResult:
        now = timezone.now()
        back, failed = self._expired_leases(now)
        resent = self._resend(now)
        moved = self._move_stuck_runs()
        result = SweepResult(back, failed, resent, moved)
        if any(result.as_dict().values()):
            logger.info("Research sweep: %s", result.as_dict())
        return result

    def _expired_leases(self, now) -> tuple[int, int]:
        back = failed = 0
        for step in ResearchStep.objects.filter(status=StepStatus.RUNNING, locked_until__lt=now).select_related("run"):
            if step.attempts >= configurations.research_step_max_attempts:
                changed = ResearchStep.objects.filter(pk=step.pk, status=StepStatus.RUNNING, locked_until__lt=now).update(
                    status=StepStatus.FAILED, finished_at=now, locked_until=None, failure_code="LEASE_EXPIRED", updated_at=now
                )
                if changed:
                    failed += 1
                    ResearchRuns.finish(step.run_id, RunStatus.FAILED, f"step {step.position} ({step.agent_type}) failed: LEASE_EXPIRED")
            else:
                changed = ResearchStep.objects.filter(pk=step.pk, status=StepStatus.RUNNING, locked_until__lt=now).update(
                    status=StepStatus.READY, locked_until=None, enqueued_at=None, updated_at=now
                )
                back += 1 if changed else 0
        return back, failed

    def _resend(self, now) -> int:
        stale = now - timedelta(seconds=RESEND_AFTER_SECONDS)
        sent = 0
        ready = ResearchStep.objects.filter(
            Q(enqueued_at__isnull=True) | Q(enqueued_at__lt=stale), status=StepStatus.READY, run__status__in=ACTIVE_STATUSES
        ).select_related("run")
        for step in ready:
            sent += 1 if enqueue_step(step, step.run.lane) else 0
        return sent

    def _move_stuck_runs(self) -> int:
        """An active run with no READY or RUNNING step is waiting for someone to move it on (a crash between two updates,
        or a run that could not be sent because the broker was down)."""
        moving = ResearchRun.objects.filter(status__in=ACTIVE_STATUSES).exclude(
            steps__status__in=(StepStatus.READY, StepStatus.RUNNING)
        )
        count = 0
        for run_id in list(moving.values_list("pk", flat=True)):
            ResearchRuns.advance(run_id)
            count += 1
        return count
