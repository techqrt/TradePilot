from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from tradepilot_apps.common.models import AgentType, QueryOutcome
from tradepilot_apps.companies.models import Company
from tradepilot_apps.research.models import ProviderCallLog, ResearchRun, ResearchStep, RunLane, RunStatus, StepStatus
from tradepilot_apps.research.providers.base import GroundedAnswer
from tradepilot_apps.research.services.handlers import BudgetExhausted, GroundedBudgetExhausted, RetryLater
from tradepilot_apps.research.services.queue import InMemoryRunQueue, use_run_queue
from tradepilot_apps.research.services.runs import ResearchRuns
from tradepilot_apps.research.tests.helpers import ResearchTestCase

AGENTS = (AgentType.IDENTITY, AgentType.COMPANY, AgentType.BUSINESS_MODEL)


class StartTests(ResearchTestCase):
    def three_agents(self):
        return [self.register(agent) for agent in AGENTS]

    def test_a_run_has_one_step_per_agent_in_order_and_only_the_first_is_sent(self) -> None:
        self.three_agents()
        run = ResearchRuns.start(self.company.pk, self.user.pk)
        steps = list(run.steps.all())
        self.assertEqual([(s.position, s.agent_type) for s in steps], [(1, "IDENTITY"), (2, "COMPANY"), (3, "BUSINESS_MODEL")])
        self.assertEqual([s.status for s in steps], ["READY", "PENDING", "PENDING"])
        self.assertEqual(self.queue.sent, [(steps[0].step_id, "research_interactive")])
        self.assertIsNotNone(ResearchStep.objects.get(pk=steps[0].pk).enqueued_at)
        self.assertEqual((run.status, run.max_source_queries, run.requested_by_id, run.lane), ("PLANNED", 20, self.user.pk, "INTERACTIVE"))

    def test_the_order_follows_the_agent_order_not_the_registration_order(self) -> None:
        for agent in (AgentType.BUSINESS_MODEL, AgentType.IDENTITY, AgentType.COMPANY):
            self.register(agent)
        run = ResearchRuns.start(self.company.pk, self.user.pk)
        self.assertEqual([s.agent_type for s in run.steps.all()], ["IDENTITY", "COMPANY", "BUSINESS_MODEL"])

    def test_the_bulk_lane_uses_the_bulk_queue(self) -> None:
        self.register()
        ResearchRuns.start(self.company.pk, self.user.pk, lane=RunLane.BULK)
        self.assertEqual(self.queue.sent[0][1], "research_bulk")

    def test_starting_again_while_a_run_is_active_returns_that_run(self) -> None:
        self.register()
        first = ResearchRuns.start(self.company.pk, self.user.pk)
        again = ResearchRuns.start(self.company.pk, self.other_user.pk)
        self.assertEqual(again.pk, first.pk)
        self.assertEqual((ResearchRun.objects.count(), len(self.queue.sent)), (1, 1))

    def test_the_database_itself_refuses_a_second_active_run(self) -> None:
        self.register()
        run = ResearchRuns.start(self.company.pk, self.user.pk)
        for lane in ("INTERACTIVE", "BULK"):  # a second run in either lane is refused
            with self.subTest(lane=lane), self.assertRaises(IntegrityError), transaction.atomic():
                ResearchRun.objects.create(company=self.company, objective="x", max_source_queries=5, requested_by=self.user, lane=lane)
        ResearchRuns.finish(run.pk, RunStatus.CANCELLED, "done")
        ResearchRun.objects.create(company=self.company, objective="x", max_source_queries=5, requested_by=self.user)  # fine once the first ended

    def test_nothing_starts_without_steps_or_for_a_gone_company(self) -> None:
        self.assertIsNone(ResearchRuns.start(self.company.pk, self.user.pk))  # no agent has a handler yet
        self.register()
        gone = Company.create("Gone Co", self.user.pk)
        Company.remove(gone.pk)
        self.assertIsNone(ResearchRuns.start(gone.pk, self.user.pk))
        self.assertIsNone(ResearchRuns.start(999999, self.user.pk))
        self.assertEqual(ResearchRun.objects.count(), 0)

    def test_the_daily_caps_stop_a_person_and_then_everyone(self) -> None:
        self.register()
        self.configure(research_max_runs_per_user_per_day=2, research_max_runs_per_day=3)
        companies = [Company.create(f"Co {number}", self.user.pk) for number in range(6)]
        outcomes = [ResearchRuns.start(companies[0].pk, self.user.pk), ResearchRuns.start(companies[1].pk, self.user.pk),
                    ResearchRuns.start(companies[2].pk, self.user.pk),  # this person is over their cap
                    ResearchRuns.start(companies[3].pk, self.other_user.pk),  # fine: the third run of the day overall
                    ResearchRuns.start(companies[4].pk, self.other_user.pk)]  # everyone is over the cap
        self.assertEqual([run is not None for run in outcomes], [True, True, False, True, False])

    def test_yesterdays_runs_do_not_count_against_todays_cap(self) -> None:
        self.register()
        self.configure(research_max_runs_per_user_per_day=1)
        old = ResearchRuns.start(self.company.pk, self.user.pk)
        ResearchRuns.finish(old.pk, RunStatus.CANCELLED, "x")
        ResearchRun.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=1, minutes=1))
        other = Company.create("Second Co", self.user.pk)
        self.assertIsNotNone(ResearchRuns.start(other.pk, self.user.pk))

    def test_when_the_broker_is_down_the_run_waits_and_nothing_is_lost(self) -> None:
        self.register()
        use_run_queue(InMemoryRunQueue(fail=True))
        run = ResearchRuns.start(self.company.pk, self.user.pk)
        step = run.steps.get()
        self.assertEqual((run.status, step.status, step.enqueued_at), ("PLANNED", "READY", None))

    def test_when_no_queue_is_configured_the_run_waits_too(self) -> None:
        self.register()
        use_run_queue(InMemoryRunQueue(available=False))
        step = ResearchRuns.start(self.company.pk, self.user.pk).steps.get()
        self.assertEqual((step.status, step.enqueued_at), ("READY", None))


class ConstraintTests(ResearchTestCase):
    def make_run(self) -> ResearchRun:
        return ResearchRun.objects.create(company=self.company, objective="x", max_source_queries=5, requested_by=self.user)

    def test_step_rules_are_in_the_database(self) -> None:
        run = self.make_run()
        ResearchStep.objects.create(run=run, agent_type="IDENTITY", position=1)
        now = timezone.now()
        bad = [
            dict(position=1),  # position taken
            dict(position=0),  # positions start at 1
            dict(position=2, status="RUNNING"),  # running needs a lease
            dict(position=2, status="DONE"),  # finished needs a time
            dict(position=2, started_at=now, finished_at=now - timedelta(seconds=1), status="DONE"),
        ]
        for fields in bad:
            with self.subTest(fields=fields), self.assertRaises(IntegrityError), transaction.atomic():
                ResearchStep.objects.create(run=run, agent_type="COMPANY", **fields)
        ResearchStep.objects.create(run=run, agent_type="COMPANY", position=2, status="RUNNING", locked_until=now)
        ResearchStep.objects.create(run=run, agent_type="TRADE", position=3, status="DONE", finished_at=now)


class LifecycleTests(ResearchTestCase):
    def start(self, *agents, **options):
        handlers = [self.register(agent, **options) for agent in (agents or AGENTS)]
        return ResearchRuns.start(self.company.pk, self.user.pk), handlers

    def test_steps_run_one_after_another_and_the_run_ends_when_all_are_done(self) -> None:
        run, handlers = self.start()
        self.assertEqual(self.deliver_all(), 3)
        run.refresh_from_db()
        self.assertEqual((run.status, run.stop_reason), (RunStatus.STOPPED_THRESHOLDS_MET, "all planned steps finished"))
        self.assertEqual([s.status for s in run.steps.all()], ["DONE"] * 3)
        self.assertEqual([len(h.calls) for h in handlers], [1, 1, 1])
        self.assertIsNotNone(run.started_at)
        self.assertIsNotNone(run.finished_at)
        self.assertEqual(run.steps.first().attempts, 1)

    def test_the_next_step_is_not_sent_until_the_one_before_it_is_done(self) -> None:
        run, _ = self.start()
        self.assertEqual(len(self.queue.sent), 1)
        self.runner.run(self.queue.sent.pop()[0])
        self.assertEqual([s.status for s in run.steps.all()], ["DONE", "READY", "PENDING"])
        self.assertEqual(len(self.queue.sent), 1)

    def test_a_message_delivered_twice_does_the_work_once(self) -> None:
        run, handlers = self.start(AgentType.IDENTITY)
        step_id = self.queue.sent[0][0]
        self.runner.run(step_id)
        self.runner.run(step_id)
        self.assertEqual(len(handlers[0].calls), 1)
        self.assertEqual(ResearchStep.objects.get(pk=step_id).attempts, 1)

    def test_calls_are_counted_on_the_step_and_the_run_and_logged_without_text(self) -> None:
        run, _ = self.start(AgentType.IDENTITY, asks=3)
        self.deliver_all()
        run.refresh_from_db()
        self.assertEqual((run.queries_used, run.steps.get().queries_used), (3, 3))
        self.assertEqual(ProviderCallLog.objects.count(), 3)

    def test_the_budget_ends_the_run_and_skips_what_is_left(self) -> None:
        self.configure(max_source_queries_per_run=2)
        run, _ = self.start(AgentType.IDENTITY, AgentType.COMPANY, asks=3)
        self.deliver_all()
        run.refresh_from_db()
        self.assertEqual((run.status, run.queries_used), (RunStatus.STOPPED_BUDGET, 2))
        self.assertEqual([s.status for s in run.steps.all()], ["SKIPPED", "SKIPPED"])
        self.assertEqual(ProviderCallLog.objects.count(), 2)  # the third call was never made

    def test_a_run_whose_budget_is_spent_does_not_start_the_next_step(self) -> None:
        self.configure(max_source_queries_per_run=2)
        run, handlers = self.start(AgentType.IDENTITY, AgentType.COMPANY, asks=2)
        self.deliver_all()
        run.refresh_from_db()
        self.assertEqual((run.status, run.queries_used, [s.status for s in run.steps.all()]), (RunStatus.STOPPED_BUDGET, 2, ["DONE", "SKIPPED"]))
        self.assertEqual(len(handlers[1].calls), 0)

    def test_two_paid_search_steps_in_a_row_without_new_evidence_end_the_run(self) -> None:
        run, handlers = self.start(AgentType.IDENTITY, AgentType.COMPANY, AgentType.BUSINESS_MODEL, asks=1, added_evidence=False)
        self.deliver_all()
        run.refresh_from_db()
        self.assertEqual((run.status, run.stop_reason), (RunStatus.STOPPED_NO_PROGRESS, "no new evidence in the last two paid-search steps"))
        self.assertEqual([s.status for s in run.steps.all()], ["DONE", "DONE", "SKIPPED"])
        self.assertEqual(len(handlers[2].calls), 0)

    def test_cheap_steps_without_evidence_never_end_the_run(self) -> None:
        run, handlers = self.start(AgentType.IDENTITY, AgentType.COMPANY, AgentType.BUSINESS_MODEL, asks=0, added_evidence=False)
        self.deliver_all()
        run.refresh_from_db()
        self.assertEqual((run.status, run.stop_reason), (RunStatus.STOPPED_THRESHOLDS_MET, "all planned steps finished"))
        self.assertEqual([len(h.calls) for h in handlers], [1, 1, 1])

    def test_cheap_steps_in_between_do_not_break_or_extend_the_count_of_paid_ones(self) -> None:
        agents = (AgentType.IDENTITY, AgentType.COMPANY, AgentType.BUSINESS_MODEL, AgentType.PRODUCT)
        run, handlers = self.start(*agents, added_evidence=False)
        handlers[0].asks = handlers[2].asks = 1  # paid: steps 1 and 3; cheap: steps 2 and 4
        self.deliver_all()
        run.refresh_from_db()
        self.assertEqual((run.status, [s.status for s in run.steps.all()]), (RunStatus.STOPPED_NO_PROGRESS, ["DONE", "DONE", "DONE", "SKIPPED"]))

    def test_a_search_the_model_answered_from_memory_without_searching_does_not_count(self) -> None:
        from tradepilot_apps.common.models import QueryOutcome
        from tradepilot_apps.research.providers.base import GroundedAnswer

        self.provider._respond = lambda prompt: GroundedAnswer(outcome=QueryOutcome.FOUND, text="from memory", model="fake-model", tokens_in=10, tokens_out=5)
        run, _ = self.start(AgentType.IDENTITY, AgentType.COMPANY, AgentType.BUSINESS_MODEL, asks=1, added_evidence=False)
        self.deliver_all()
        run.refresh_from_db()
        self.assertEqual((run.status, ProviderCallLog.objects.filter(searches__gt=0).count()), (RunStatus.STOPPED_THRESHOLDS_MET, 0))
        self.assertEqual(ProviderCallLog.objects.filter(kind="SEARCH").count(), 3)

    def test_plain_model_calls_are_not_paid_searches_and_do_not_count(self) -> None:
        run, handlers = self.start(AgentType.IDENTITY, AgentType.COMPANY, AgentType.BUSINESS_MODEL, added_evidence=False)
        for handler in handlers:
            handler.before = lambda context: context.generate("question", label="test.plain", fields_asked=1)
        self.deliver_all()
        run.refresh_from_db()
        self.assertEqual((run.status, run.queries_used), (RunStatus.STOPPED_THRESHOLDS_MET, 3))
        self.assertEqual(ProviderCallLog.objects.filter(kind="TEXT").count(), 3)

    def test_a_paid_step_that_found_something_resets_the_count(self) -> None:
        agents = (AgentType.IDENTITY, AgentType.COMPANY, AgentType.BUSINESS_MODEL, AgentType.PRODUCT)
        run, handlers = self.start(*agents, asks=1, added_evidence=False)
        handlers[1].added_evidence = True
        self.deliver_all()
        run.refresh_from_db()
        self.assertEqual((run.status, [s.status for s in run.steps.all()]), (RunStatus.STOPPED_THRESHOLDS_MET, ["DONE"] * 4))

    def test_one_step_without_evidence_does_not_end_the_run(self) -> None:
        run, _ = self.start(AgentType.IDENTITY, AgentType.COMPANY, AgentType.BUSINESS_MODEL)
        from tradepilot_apps.research.services.handlers import HANDLERS
        HANDLERS[AgentType.COMPANY].added_evidence = False
        self.deliver_all()
        run.refresh_from_db()
        self.assertEqual(run.status, RunStatus.STOPPED_THRESHOLDS_MET)

    def test_a_handler_can_stop_the_run_with_a_reason(self) -> None:
        run, _ = self.start(AgentType.IDENTITY, AgentType.COMPANY)
        from tradepilot_apps.research.services.handlers import HANDLERS
        HANDLERS[AgentType.IDENTITY].stop_reason = "identity not confirmed"
        self.deliver_all()
        run.refresh_from_db()
        self.assertEqual((run.status, run.stop_reason), (RunStatus.STOPPED_NO_PROGRESS, "identity not confirmed"))
        self.assertEqual([s.status for s in run.steps.all()], ["DONE", "SKIPPED"])

    def test_the_identity_confidence_at_start_and_end_is_kept(self) -> None:
        Company.record_identity(self.company.pk, 40)
        run, _ = self.start(AgentType.IDENTITY)
        self.runner.run(self.queue.sent.pop()[0])
        Company.record_identity(self.company.pk, 97)
        ResearchRuns.finish(run.pk, RunStatus.CANCELLED, "x")  # already finished by the single step; no second finish
        run.refresh_from_db()
        self.assertEqual(run.identity_confidence_at_start, 40)
        self.assertEqual(run.identity_confidence_at_end, 40)  # read when the run ended

    def test_cancel_skips_the_steps_that_have_not_started_and_the_run_stays_cancelled(self) -> None:
        run, handlers = self.start()
        self.assertTrue(ResearchRuns.cancel(run.pk))
        self.assertFalse(ResearchRuns.cancel(run.pk))
        self.assertEqual({s.status for s in run.steps.all()}, {"SKIPPED"})  # at once, including the step already sent
        self.assertEqual(self.deliver_all(), 1)  # the step already sent is delivered...
        run.refresh_from_db()
        self.assertEqual(run.status, RunStatus.CANCELLED)
        self.assertEqual([len(h.calls) for h in handlers], [0, 0, 0])  # ...and does nothing
        self.assertEqual({s.status for s in run.steps.all()}, {"SKIPPED"})

    def test_a_step_found_ready_in_a_finished_run_is_skipped_not_run(self) -> None:
        run, handlers = self.start(AgentType.IDENTITY)
        step = run.steps.get()
        ResearchRuns.cancel(run.pk)
        ResearchStep.objects.filter(pk=step.pk).update(status="READY", finished_at=None)  # the shape a race would leave
        self.runner.run(step.step_id)
        step.refresh_from_db()
        self.assertEqual((step.status, handlers[0].calls), ("SKIPPED", []))

    def test_advancing_while_a_step_is_ready_or_running_changes_nothing(self) -> None:
        run, _ = self.start()
        self.queue.sent.clear()
        ResearchRuns.advance(run.pk)  # step 1 is READY
        self.assertEqual(([s.status for s in run.steps.all()], self.queue.sent), (["READY", "PENDING", "PENDING"], []))
        step = run.steps.get(position=1)
        self.runner._claim(step.step_id)  # now RUNNING
        ResearchRuns.advance(run.pk)
        self.assertEqual(([s.status for s in run.steps.all()], self.queue.sent), (["RUNNING", "PENDING", "PENDING"], []))

    def test_a_run_that_ended_while_a_step_was_running_does_not_come_back(self) -> None:
        run, _ = self.start(AgentType.IDENTITY, AgentType.COMPANY, before=lambda context: ResearchRuns.cancel(context.run.run_id))
        self.deliver_all()
        run.refresh_from_db()
        self.assertEqual(run.status, RunStatus.CANCELLED)
        self.assertEqual(self.queue.sent, [])


class RetryAndFailureTests(ResearchTestCase):
    def start(self, **options):
        handler = self.register(AgentType.IDENTITY, **options)
        run = ResearchRuns.start(self.company.pk, self.user.pk)
        return run, handler, run.steps.get()

    def test_when_the_shared_limiter_says_wait_the_step_goes_back_without_using_an_attempt_or_a_call(self) -> None:
        self.guard = type(self.guard)(self.store, 1)
        self.runner = type(self.runner)(self.gateway, self.guard)
        self.guard.seconds_to_wait()  # another worker used the only call this minute
        run, handler, step = self.start(asks=1)
        outcome = self.runner.run(step.step_id)
        step.refresh_from_db()
        run.refresh_from_db()
        self.assertTrue(outcome.retry_after and outcome.retry_after > 0)
        self.assertEqual((step.status, step.attempts, step.queries_used, run.queries_used), ("READY", 0, 0, 0))
        self.assertEqual(self.provider.prompts, [])

    def test_a_provider_failure_counts_an_attempt_and_waits_longer_each_time(self) -> None:
        self.provider._respond = lambda prompt: GroundedAnswer(outcome=QueryOutcome.RATE_LIMITED, status_code=429)
        run, handler, step = self.start(asks=1)
        waits = []
        for _ in range(2):
            waits.append(self.runner.run(step.step_id).retry_after)
        step.refresh_from_db()
        self.assertEqual(waits, [60, 120])
        self.assertEqual((step.status, step.attempts, step.queries_used), ("READY", 2, 2))

    def test_after_the_last_attempt_the_step_and_the_run_fail_with_a_short_code(self) -> None:
        self.provider._respond = lambda prompt: GroundedAnswer(outcome=QueryOutcome.UNAVAILABLE, detail="SECRET-PROVIDER-TEXT")
        run, handler, step = self.start(asks=1)
        for _ in range(3):
            self.runner.run(step.step_id)
        step.refresh_from_db()
        run.refresh_from_db()
        self.assertEqual((step.status, step.attempts, step.failure_code), ("FAILED", 3, "UNAVAILABLE"))
        self.assertEqual((run.status, run.stop_reason), (RunStatus.FAILED, "step 1 (IDENTITY) failed: UNAVAILABLE"))
        self.assertNotIn("SECRET-PROVIDER-TEXT", f"{step.failure_code}{run.stop_reason}")

    def test_the_attempt_limit_comes_from_the_settings(self) -> None:
        self.configure(research_step_max_attempts=1)
        self.provider._respond = lambda prompt: GroundedAnswer(outcome=QueryOutcome.ERROR)
        run, handler, step = self.start(asks=1)
        self.runner.run(step.step_id)
        self.assertEqual(ResearchStep.objects.get(pk=step.pk).status, "FAILED")

    def test_a_failure_then_a_success_finishes_normally(self) -> None:
        answers = [GroundedAnswer(outcome=QueryOutcome.RATE_LIMITED, status_code=429)]
        from tradepilot_apps.research.providers.fake import found
        self.provider._respond = lambda prompt: answers.pop() if answers else found("ok", ("https://a.example", "a.example"))
        run, handler, step = self.start(asks=1)
        self.runner.run(step.step_id)
        self.runner.run(step.step_id)
        step.refresh_from_db()
        run.refresh_from_db()
        self.assertEqual((step.status, step.attempts, run.status), ("DONE", 2, RunStatus.STOPPED_THRESHOLDS_MET))

    def test_a_handler_crash_is_a_failed_attempt_and_its_text_is_not_stored(self) -> None:
        def explode(context):
            raise ValueError("CRASH-TEXT with company data")
        run, handler, step = self.start(before=explode)
        with self.assertLogs(level="ERROR"):
            outcome = self.runner.run(step.step_id)
        step.refresh_from_db()
        self.assertEqual((outcome.retry_after, step.status, step.attempts), (60, "READY", 1))
        for _ in range(2):
            with self.assertLogs(level="ERROR"):
                self.runner.run(step.step_id)
        step.refresh_from_db()
        self.assertEqual((step.status, step.failure_code), ("FAILED", "EXCEPTION"))
        self.assertNotIn("CRASH-TEXT", step.failure_code + ResearchRun.objects.get().stop_reason)

    def test_research_switched_off_mid_run_fails_the_run(self) -> None:
        from tradepilot_apps.research.providers.gateway import ResearchGateway
        self.runner = type(self.runner)(ResearchGateway(self.provider, require_enabled=True), self.guard)
        run, handler, step = self.start(asks=1)
        self.runner.run(step.step_id)
        step.refresh_from_db()
        run.refresh_from_db()
        self.assertEqual((step.status, step.failure_code, run.status), ("FAILED", "RESEARCH_OFF", RunStatus.FAILED))

    def test_one_outage_trips_the_breaker_for_every_run(self) -> None:
        self.guard = type(self.guard)(self.store, 100000, threshold=2, open_seconds=30)
        self.runner = type(self.runner)(self.gateway, self.guard)
        self.provider._respond = lambda prompt: GroundedAnswer(outcome=QueryOutcome.UNAVAILABLE)
        run, handler, step = self.start(asks=1)
        self.runner.run(step.step_id)
        self.runner.run(step.step_id)  # second failure opens the breaker
        other = Company.create("Other Co", self.user.pk)
        other_step = ResearchRuns.start(other.pk, self.user.pk).steps.get()
        before = len(self.provider.prompts)
        outcome = self.runner.run(other_step.step_id)
        self.assertTrue(outcome.retry_after and outcome.retry_after <= 30)
        self.assertEqual(len(self.provider.prompts), before)  # no call reached the provider
        self.assertEqual(ResearchStep.objects.get(pk=other_step.pk).attempts, 0)

    def test_a_step_with_no_handler_fails_the_run(self) -> None:
        run, handler, step = self.start()
        from tradepilot_apps.research.services.handlers import HANDLERS
        HANDLERS.clear()
        self.runner.run(step.step_id)
        step.refresh_from_db()
        self.assertEqual((step.status, step.failure_code), ("FAILED", "NO_HANDLER"))
        self.assertEqual(ResearchRun.objects.get().status, RunStatus.FAILED)


class RetryLaterTests(ResearchTestCase):
    def test_retry_later_carries_the_seconds(self) -> None:
        self.assertEqual(RetryLater(7).seconds, 7)


class GroundedBudgetTests(ResearchTestCase):
    """The paid searches have their own small budget inside the total one; plain calls and page reads do not use it."""

    def start(self, **options):
        handler = self.register(AgentType.IDENTITY, **options)
        run = ResearchRuns.start(self.company.pk, self.user.pk)
        return run, handler

    def test_the_run_gets_its_grounded_allowance_from_the_settings(self) -> None:
        self.configure(max_grounded_calls_per_run=7)
        run, _ = self.start()
        self.assertEqual((run.max_source_queries, run.max_grounded_queries, run.grounded_queries_used), (20, 7, 0))

    def test_with_no_separate_limit_the_searches_may_use_the_whole_call_budget(self) -> None:
        self.configure(max_grounded_calls_per_run=None, max_source_queries_per_run=12)
        run, _ = self.start()
        self.assertEqual((run.max_source_queries, run.max_grounded_queries), (12, 12))

    def test_a_search_is_then_refused_only_when_the_whole_budget_is_spent(self) -> None:
        self.configure(max_grounded_calls_per_run=None, max_source_queries_per_run=3)
        run, _ = self.start()
        self.assertEqual([ResearchRuns.spend_query(run.pk, grounded=True) for _ in range(4)], ["OK", "OK", "OK", "TOTAL"])

    def test_a_limit_that_is_set_still_applies(self) -> None:
        self.configure(max_grounded_calls_per_run=1, max_source_queries_per_run=12)
        run, _ = self.start()
        self.assertEqual([ResearchRuns.spend_query(run.pk, grounded=True) for _ in range(2)], ["OK", "GROUNDED"])

    def test_spending_says_which_budget_is_used_up(self) -> None:
        run, _ = self.start()
        ResearchRun.objects.filter(pk=run.pk).update(max_source_queries=3, max_grounded_queries=1)
        self.assertEqual(ResearchRuns.spend_query(run.pk, grounded=True), "OK")
        self.assertEqual(ResearchRuns.spend_query(run.pk, grounded=True), "GROUNDED")
        self.assertEqual(ResearchRuns.spend_query(run.pk, grounded=False), "OK")
        self.assertEqual(ResearchRuns.spend_query(run.pk, grounded=False), "OK")
        self.assertEqual(ResearchRuns.spend_query(run.pk, grounded=False), "TOTAL")
        self.assertEqual(ResearchRuns.spend_query(run.pk, grounded=True), "TOTAL")  # the total wins when both are used up
        run.refresh_from_db()
        self.assertEqual((run.queries_used, run.grounded_queries_used), (3, 1))

    def test_a_refused_grounded_search_costs_nothing(self) -> None:
        run, _ = self.start()
        ResearchRun.objects.filter(pk=run.pk).update(max_grounded_queries=0)
        before = ResearchRun.objects.get(pk=run.pk).queries_used
        self.assertEqual(ResearchRuns.spend_query(run.pk, grounded=True), "GROUNDED")
        self.assertEqual(ResearchRun.objects.get(pk=run.pk).queries_used, before)

    def test_the_database_keeps_the_grounded_counts_in_order(self) -> None:
        run, _ = self.start()
        for fields in ({"grounded_queries_used": 5, "queries_used": 5, "max_grounded_queries": 4},  # over its own budget
                       {"grounded_queries_used": 2, "queries_used": 1}):  # more grounded than total
            with self.subTest(fields=fields), self.assertRaises(IntegrityError), transaction.atomic():
                ResearchRun.objects.filter(pk=run.pk).update(**fields)

    def test_a_handler_sees_the_grounded_limit_and_can_carry_on_without_the_search(self) -> None:
        self.configure(max_grounded_calls_per_run=1)
        seen = []

        def search_twice(context):
            context.ask("first", label="test.search")
            try:
                context.ask("second", label="test.search")
            except GroundedBudgetExhausted:
                seen.append("limit")
            context.generate("a plain call still works", label="test.text")

        run, _ = self.start(before=search_twice)
        self.deliver_all()
        run.refresh_from_db()
        self.assertEqual((seen, run.grounded_queries_used, run.queries_used, run.status), (["limit"], 1, 2, RunStatus.STOPPED_THRESHOLDS_MET))
        self.assertEqual(len(self.provider.prompts), 1)  # one search reached the provider
        self.assertEqual(len(self.provider.text_prompts), 1)

    def test_a_handler_that_does_not_expect_the_limit_ends_its_step_quietly(self) -> None:
        self.configure(max_grounded_calls_per_run=0)
        run, handler = self.start(asks=1)
        self.deliver_all()
        run.refresh_from_db()
        step = run.steps.get()
        self.assertEqual((step.status, step.failure_code, step.queries_used, run.status), ("DONE", "", 0, RunStatus.STOPPED_THRESHOLDS_MET))

    def test_a_plain_call_counts_in_the_total_but_not_as_grounded(self) -> None:
        run, _ = self.start(before=lambda context: context.generate("plain", label="test.text"))
        self.deliver_all()
        run.refresh_from_db()
        self.assertEqual((run.queries_used, run.grounded_queries_used), (1, 0))
        self.assertEqual(ProviderCallLog.objects.get().endpoint_name, "fake:fake-model:text")

    def test_the_limiter_and_the_total_budget_apply_to_plain_calls_too(self) -> None:
        self.configure(max_source_queries_per_run=1)
        run, _ = self.start(before=lambda context: (context.generate("one", label="test.text"), context.generate("two", label="test.text")))
        self.deliver_all()
        run.refresh_from_db()
        self.assertEqual((run.status, run.queries_used), (RunStatus.STOPPED_BUDGET, 1))
        self.guard = type(self.guard)(self.store, 1)
        self.runner = type(self.runner)(self.gateway, self.guard)
        self.guard.seconds_to_wait()
        other = Company.create("Other Co", self.user.pk)
        self.register(AgentType.IDENTITY, before=lambda context: context.generate("held back", label="test.text"))
        step = ResearchRuns.start(other.pk, self.user.pk).steps.get()
        self.assertGreater(self.runner.run(step.step_id).retry_after, 0)
        self.assertEqual(len(self.provider.text_prompts), 1)  # the held-back call never reached the provider
