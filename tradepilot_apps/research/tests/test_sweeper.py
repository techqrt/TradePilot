from datetime import timedelta

from django.utils import timezone

from tradepilot_apps.common.models import AgentType
from tradepilot_apps.research.models import ResearchRun, ResearchStep, RunStatus
from tradepilot_apps.research.services.queue import InMemoryRunQueue, use_run_queue
from tradepilot_apps.research.services.runner import LEASE_SECONDS
from tradepilot_apps.research.services.runs import ResearchRuns
from tradepilot_apps.research.services.sweeper import RESEND_AFTER_SECONDS, Sweeper
from tradepilot_apps.research.tests.helpers import ResearchTestCase


class SweeperTests(ResearchTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.handler = self.register(AgentType.IDENTITY)
        self.register(AgentType.COMPANY)
        self.run_ = ResearchRuns.start(self.company.pk, self.user.pk)
        self.first = self.run_.steps.get(position=1)

    def crash_after_claim(self) -> ResearchStep:
        """A worker claims the step and dies: the step stays RUNNING with a lease."""
        self.queue.sent.clear()
        self.runner._claim(self.first.step_id)
        return ResearchStep.objects.get(pk=self.first.pk)

    def expire(self, step: ResearchStep) -> None:
        ResearchStep.objects.filter(pk=step.pk).update(locked_until=timezone.now() - timedelta(seconds=1))

    def test_a_live_lease_is_left_alone(self) -> None:
        step = self.crash_after_claim()
        result = Sweeper().sweep()
        step.refresh_from_db()
        self.assertEqual((step.status, result.expired_back_to_ready, self.queue.sent), ("RUNNING", 0, []))
        self.assertGreaterEqual(step.locked_until, timezone.now() + timedelta(seconds=LEASE_SECONDS - 5))

    def test_an_expired_lease_puts_the_step_back_and_it_runs_again(self) -> None:
        step = self.crash_after_claim()
        self.expire(step)
        result = Sweeper().sweep()
        step.refresh_from_db()
        self.assertEqual((result.expired_back_to_ready, step.status, step.attempts), (1, "READY", 1))
        self.assertEqual(self.queue.sent, [(step.step_id, "research_interactive")])
        self.deliver_all()
        self.assertEqual(self.handler.calls, [step.step_id])
        self.assertEqual(ResearchStep.objects.get(pk=step.pk).attempts, 2)

    def test_a_step_that_keeps_losing_its_worker_fails_for_good(self) -> None:
        step = self.crash_after_claim()
        ResearchStep.objects.filter(pk=step.pk).update(attempts=3)
        self.expire(step)
        result = Sweeper().sweep()
        step.refresh_from_db()
        self.run_.refresh_from_db()
        self.assertEqual((result.expired_failed, step.status, step.failure_code), (1, "FAILED", "LEASE_EXPIRED"))
        self.assertEqual((self.run_.status, self.queue.sent), (RunStatus.FAILED, []))

    def test_a_ready_step_that_was_never_sent_is_sent(self) -> None:
        self.queue.sent.clear()
        ResearchStep.objects.filter(pk=self.first.pk).update(enqueued_at=None)
        self.assertEqual(Sweeper().sweep().resent, 1)
        self.assertEqual(self.queue.sent, [(self.first.step_id, "research_interactive")])

    def test_a_recently_sent_step_is_not_sent_again_but_an_old_one_is(self) -> None:
        self.queue.sent.clear()
        self.assertEqual(Sweeper().sweep().resent, 0)
        ResearchStep.objects.filter(pk=self.first.pk).update(enqueued_at=timezone.now() - timedelta(seconds=RESEND_AFTER_SECONDS + 5))
        self.assertEqual(Sweeper().sweep().resent, 1)

    def test_a_run_started_while_the_broker_was_down_is_sent_once_it_is_back(self) -> None:
        down = InMemoryRunQueue(fail=True)
        use_run_queue(down)
        other = ResearchRuns.start(__import__("tradepilot_apps.companies.models", fromlist=["Company"]).Company.create("Other Co", self.user.pk).pk, self.user.pk)
        step = other.steps.get(position=1)
        self.assertIsNone(step.enqueued_at)
        use_run_queue(self.queue)
        self.queue.sent.clear()
        Sweeper().sweep()
        self.assertIn((step.step_id, "research_interactive"), self.queue.sent)

    def test_finished_runs_are_never_resent(self) -> None:
        self.queue.sent.clear()
        ResearchRuns.cancel(self.run_.pk)
        self.assertEqual(Sweeper().sweep().resent, 0)
        ResearchStep.objects.filter(pk=self.first.pk).update(status="READY", enqueued_at=None, finished_at=None)  # a step a race left behind
        self.assertEqual(Sweeper().sweep().resent, 0)
        self.assertEqual(self.queue.sent, [])

    def test_a_run_stuck_between_two_steps_is_moved_on(self) -> None:
        """The worker finished step 1 and died before it made step 2 READY."""
        self.queue.sent.clear()
        now = timezone.now()
        ResearchStep.objects.filter(pk=self.first.pk).update(status="DONE", finished_at=now, added_evidence=True)
        result = Sweeper().sweep()
        second = self.run_.steps.get(position=2)
        self.assertEqual((result.runs_moved_on, second.status), (1, "READY"))
        self.assertEqual(self.queue.sent, [(second.step_id, "research_interactive")])

    def test_a_run_whose_steps_are_all_done_but_still_active_is_closed(self) -> None:
        now = timezone.now()
        ResearchStep.objects.filter(run=self.run_).update(status="DONE", finished_at=now, added_evidence=True)
        Sweeper().sweep()
        self.run_.refresh_from_db()
        self.assertEqual(self.run_.status, RunStatus.STOPPED_THRESHOLDS_MET)

    def test_sweeping_twice_changes_nothing_more(self) -> None:
        step = self.crash_after_claim()
        self.expire(step)
        Sweeper().sweep()
        self.queue.sent.clear()
        second = Sweeper().sweep()
        self.assertEqual((second.as_dict(), self.queue.sent), ({"expired_back_to_ready": 0, "expired_failed": 0, "resent": 0, "runs_moved_on": 0}, []))
