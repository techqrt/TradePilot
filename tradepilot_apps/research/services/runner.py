import logging
from dataclasses import dataclass
from datetime import timedelta

from django.db.models import F, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from tradepilot.config import configurations
from tradepilot_apps.companies.models import Company
from tradepilot_apps.research.models import ACTIVE_STATUSES, ResearchRun, ResearchStep, RunStatus, StepStatus
from tradepilot_apps.research.providers.gateway import ResearchDisabled, ResearchGateway
from tradepilot_apps.research.services.handlers import (
    HANDLERS,
    BudgetExhausted,
    GroundedBudgetExhausted,
    ProviderFailed,
    RetryLater,
    StepContext,
    StepResult,
)
from tradepilot_apps.research.services.limits import ProviderGuard, default_guard
from tradepilot_apps.research.services.runs import ResearchRuns

logger = logging.getLogger(__name__)

# A claimed step is ours for this long. Longer than the task's hard time limit (120 s), so a live worker never loses its
# step, and a dead one's step comes back once the time is up. One step is one bounded piece of work, so no heartbeat.
LEASE_SECONDS = 300
MAX_BACKOFF_SECONDS = 600


@dataclass(frozen=True)
class RunnerOutcome:
    retry_after: int | None = None  # the task should run this step again after this many seconds


class StepRunner:
    """Runs one step. The Celery task is a thin wrapper around `run`, so everything that matters is tested without a broker."""

    def __init__(self, gateway: ResearchGateway | None = None, guard: ProviderGuard | None = None, reader=None) -> None:
        self._gateway = gateway
        self._guard = guard
        self._reader = reader

    def run(self, step_id: int) -> RunnerOutcome:
        step = self._claim(step_id)
        if step is None:  # delivered twice, already done, or not ready: nothing to do
            return RunnerOutcome()
        run = ResearchRun.objects.get(pk=step.run_id)
        if run.status not in ACTIVE_STATUSES:
            self._finish_step(step, StepStatus.SKIPPED)
            return RunnerOutcome()
        self._begin(run)
        handler = HANDLERS.get(step.agent_type)
        if handler is None:
            return self._fail_for_good(step, run, "NO_HANDLER")
        context = StepContext(
            run, step, self._gateway or ResearchGateway(), self._guard or default_guard(),
            spend=lambda grounded: ResearchRuns.spend_query(run.run_id, grounded), reader=self._reader,
        )
        try:
            result = handler.run(context)
        except RetryLater as wait:
            self._release(step, attempt_counts=False, queries=context.queries)
            return RunnerOutcome(retry_after=wait.seconds)
        except BudgetExhausted:
            self._finish_step(step, StepStatus.SKIPPED, queries=context.queries)
            ResearchRuns.finish(run.run_id, RunStatus.STOPPED_BUDGET, "the run used all of its provider calls")
            return RunnerOutcome()
        except GroundedBudgetExhausted:  # a handler that did not expect the limit: the step ends without it
            return self._complete(step, run, StepResult(), context)
        except ResearchDisabled:
            return self._fail_for_good(step, run, "RESEARCH_OFF", queries=context.queries)
        except ProviderFailed as failure:
            return self._failed_attempt(step, run, failure.outcome, context.queries)
        except Exception:  # noqa: BLE001 - a handler bug must not take the worker down; it is a failed attempt
            logger.exception("Research step crashed: step_id=%s agent=%s", step.step_id, step.agent_type)
            return self._failed_attempt(step, run, "EXCEPTION", context.queries)
        return self._complete(step, run, result, context)

    # ---- state changes (each is a conditional update) ----

    def _claim(self, step_id: int) -> ResearchStep | None:
        now = timezone.now()
        claimed = ResearchStep.objects.filter(pk=step_id, status=StepStatus.READY).update(
            status=StepStatus.RUNNING, attempts=F("attempts") + 1, locked_until=now + timedelta(seconds=LEASE_SECONDS),
            started_at=Coalesce(F("started_at"), Value(now)), updated_at=now,
        )
        return ResearchStep.objects.get(pk=step_id) if claimed else None

    def _begin(self, run: ResearchRun) -> None:
        confidence = Company.objects.filter(pk=run.company_id).values_list("identity_confidence", flat=True).first()
        now = timezone.now()
        ResearchRun.objects.filter(pk=run.pk, status=RunStatus.PLANNED).update(
            status=RunStatus.RUNNING, started_at=now, identity_confidence_at_start=confidence, updated_at=now
        )

    def _finish_step(self, step: ResearchStep, status: str, *, queries: int = 0, added_evidence: bool = False, failure_code: str = "") -> None:
        now = timezone.now()
        ResearchStep.objects.filter(pk=step.pk).update(
            status=status, finished_at=now, locked_until=None, queries_used=F("queries_used") + queries,
            added_evidence=added_evidence, failure_code=failure_code, updated_at=now,
        )

    def _release(self, step: ResearchStep, *, attempt_counts: bool, queries: int) -> None:
        """Puts a claimed step back to READY. The message that will run it again is the Celery retry, so it is stamped as sent."""
        now = timezone.now()
        ResearchStep.objects.filter(pk=step.pk, status=StepStatus.RUNNING).update(
            status=StepStatus.READY, locked_until=None, enqueued_at=now, updated_at=now,
            attempts=F("attempts") if attempt_counts else F("attempts") - 1, queries_used=F("queries_used") + queries,
        )

    def _complete(self, step: ResearchStep, run: ResearchRun, result: StepResult, context) -> RunnerOutcome:
        self._finish_step(step, StepStatus.DONE, queries=context.queries, added_evidence=result.added_evidence)
        if result.stop_reason:
            ResearchRuns.finish(run.run_id, RunStatus.STOPPED_NO_PROGRESS, result.stop_reason)
        else:
            ResearchRuns.advance(run.run_id)
        return RunnerOutcome()

    def _failed_attempt(self, step: ResearchStep, run: ResearchRun, code: str, queries: int) -> RunnerOutcome:
        if step.attempts >= configurations.research_step_max_attempts:
            return self._fail_for_good(step, run, code, queries=queries)
        self._release(step, attempt_counts=True, queries=queries)
        wait = min(60 * 2 ** (step.attempts - 1), MAX_BACKOFF_SECONDS)
        logger.warning("Research step will be tried again: step_id=%s code=%s attempt=%s", step.step_id, code, step.attempts)
        return RunnerOutcome(retry_after=wait)

    def _fail_for_good(self, step: ResearchStep, run: ResearchRun, code: str, *, queries: int = 0) -> RunnerOutcome:
        self._finish_step(step, StepStatus.FAILED, queries=queries, failure_code=code)
        ResearchRuns.finish(run.run_id, RunStatus.FAILED, f"step {step.position} ({step.agent_type}) failed: {code}")
        logger.warning("Research step failed: step_id=%s code=%s", step.step_id, code)
        return RunnerOutcome()
