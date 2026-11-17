import random
from datetime import timedelta

from django.utils import timezone

from tradepilot_apps.accounts.models import User
from tradepilot_apps.common.models import AgentType, QueryOutcome
from tradepilot_apps.companies.models import Company
from tradepilot_apps.research.models import ResearchRun, ResearchStep, RunStatus, StepStatus
from tradepilot_apps.research.providers.base import GroundedAnswer
from tradepilot_apps.research.providers.fake import found
from tradepilot_apps.research.services.limits import ProviderGuard
from tradepilot_apps.research.services.runner import StepRunner
from tradepilot_apps.research.services.runs import ResearchRuns
from tradepilot_apps.research.services.sweeper import Sweeper
from tradepilot_apps.research.tests.helpers import PASSWORD, ResearchTestCase, ScriptedHandler

COMPANIES = 100
AGENTS = (AgentType.IDENTITY, AgentType.COMPANY, AgentType.BUSINESS_MODEL)


class WorkerKilled(BaseException):
    """Not an Exception: it passes through the runner like a power cut would, leaving the step claimed."""


class CountingHandler(ScriptedHandler):
    """Counts completed work per step. A 'kill' happens before the work, so each step's work still happens once."""

    def __init__(self, agent_type: str, hurt: dict) -> None:
        super().__init__(agent_type, asks=1)
        self.hurt = hurt
        self.completed: dict[int, int] = {}

    def run(self, context):
        step_id = context.step.step_id
        if context.step.attempts == 1:
            fate = self.hurt.get(step_id)
            if fate == "kill":
                raise WorkerKilled()
        result = super().run(context)  # asks the provider once (which may fail or be held back)
        self.completed[step_id] = self.completed.get(step_id, 0) + 1
        return result


class LoadSimulationTests(ResearchTestCase):
    """A hundred companies researched at once through one queue, with messages delivered twice, workers killed in the
    middle of a step, the provider failing and the shared limiter holding calls back. Workers are simulated by taking
    messages in random order in one thread: this proves the claim, retry, lease and sweeper logic. It does not prove
    real parallelism or Redis (see docs/research-queue.md, 'Not verified')."""

    def test_a_hundred_runs_finish_with_every_step_done_exactly_once(self) -> None:
        rng = random.Random(20261102)
        clock = {"now": 600.0}
        self.guard = ProviderGuard(self.store, 40, threshold=10**6, clock=lambda: clock["now"])  # a tight ceiling: 40 calls a minute
        self.runner = StepRunner(self.gateway, self.guard)
        failures_left: dict[int, bool] = {}
        hurt: dict[int, str] = {}
        handlers = {agent: CountingHandler(agent, hurt) for agent in AGENTS}
        from tradepilot_apps.research.services.handlers import HANDLERS
        HANDLERS.update(handlers)

        def respond(prompt: str) -> GroundedAnswer:
            # The first call of ten percent of the steps fails with a rate limit; every retry succeeds.
            step_id = current["step"]
            if rng.random() < 0.1 and not failures_left.get(step_id):
                failures_left[step_id] = True
                return GroundedAnswer(outcome=QueryOutcome.RATE_LIMITED, status_code=429)
            return found("answer", ("https://a.example", "a.example"))

        current = {"step": None}
        self.provider._respond = respond
        original_run = self.runner.run

        def run_step(step_id: int):
            current["step"] = step_id
            return original_run(step_id)

        self.runner.run = run_step
        users = [User.objects.create_user(f"user{n}@example.com", PASSWORD, name=f"User {n}") for n in range(5)]
        self.configure(research_max_runs_per_day=1000, research_max_runs_per_user_per_day=1000, max_grounded_calls_per_run=50)
        runs = []
        for number in range(COMPANIES):
            company = Company.create(f"Company {number}", users[number % 5].pk)
            runs.append(ResearchRuns.start(company.pk, users[number % 5].pk))
        self.assertTrue(all(run is not None for run in runs))
        self.assertEqual(len(self.queue.sent), COMPANIES)  # the first step of every run, nothing else yet

        for step_id in ResearchStep.objects.values_list("pk", flat=True):
            if rng.random() < 0.1:
                hurt[step_id] = "kill"

        waiting: list[tuple[int, int]] = []  # (due minute, step id): retries held back until their time
        rounds = 0
        while rounds < 4000:
            rounds += 1
            active = ResearchRun.objects.filter(status__in=("PLANNED", "RUNNING")).exists()
            if not active:
                break
            clock["now"] += 20  # time passes: 20 seconds a round
            for due, step_id in [item for item in waiting if item[0] <= clock["now"]]:
                waiting.remove((due, step_id))
                self.queue.sent.append((step_id, "research_interactive"))
            if not self.queue.sent:
                # A killed worker's step comes back only when its lease runs out; the sweeper finds it.
                ResearchStep.objects.filter(status=StepStatus.RUNNING).update(locked_until=timezone.now() - timedelta(seconds=1))
                Sweeper().sweep()
                continue
            batch = [self.queue.sent.pop(rng.randrange(len(self.queue.sent))) for _ in range(min(len(self.queue.sent), 10))]
            for step_id, queue in batch:
                if rng.random() < 0.3:  # the broker delivers some messages twice
                    self.queue.sent.append((step_id, queue))
                try:
                    outcome = self.runner.run(step_id)
                except WorkerKilled:
                    continue
                if outcome.retry_after is not None:
                    waiting.append((clock["now"] + outcome.retry_after, step_id))

        self.assertLess(rounds, 4000, "the simulation did not settle")
        statuses = {status: ResearchRun.objects.filter(status=status).count() for status in RunStatus.values}
        self.assertEqual(statuses[RunStatus.STOPPED_THRESHOLDS_MET], COMPANIES, statuses)
        # Every step was done once, whatever was delivered twice or killed.
        for agent, handler in handlers.items():
            steps = list(ResearchStep.objects.filter(agent_type=agent).values_list("pk", flat=True))
            self.assertEqual(sorted(handler.completed), sorted(steps), agent)
            self.assertEqual(set(handler.completed.values()), {1}, agent)
        self.assertFalse(ResearchStep.objects.exclude(status=StepStatus.DONE).exists())
        # The budget held and the call count matches what was counted.
        for run in ResearchRun.objects.all():
            self.assertLessEqual(run.queries_used, run.max_source_queries)
        self.assertEqual(ResearchRun.objects.filter(status__in=("PLANNED", "RUNNING")).count(), 0)
        killed = [step_id for step_id, fate in hurt.items() if fate == "kill"]
        self.assertGreater(len(killed), 5)  # the test really did kill workers
        self.assertTrue(failures_left)  # and really did fail some calls
