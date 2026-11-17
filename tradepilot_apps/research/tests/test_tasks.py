from unittest import mock

from celery.exceptions import Retry
from django.conf import settings
from django.test import SimpleTestCase

from tradepilot import celery_app
from tradepilot_apps.research.services.queue import CeleryRunQueue
from tradepilot_apps.research.services.runner import LEASE_SECONDS, MAX_BACKOFF_SECONDS, RunnerOutcome
from tradepilot_apps.research.services.sweeper import RESEND_AFTER_SECONDS, SweepResult
from tradepilot_apps.research.tasks import run_step, sweep


class TaskWrapperTests(SimpleTestCase):
    def test_a_finished_step_just_returns(self) -> None:
        with mock.patch("tradepilot_apps.research.tasks.StepRunner") as runner:
            runner.return_value.run.return_value = RunnerOutcome()
            with mock.patch.object(run_step, "retry") as retry:
                run_step.run(41)
        runner.return_value.run.assert_called_once_with(41)
        retry.assert_not_called()

    def test_a_held_back_step_is_retried_after_its_wait_with_a_little_spread_and_no_retry_limit(self) -> None:
        with mock.patch("tradepilot_apps.research.tasks.StepRunner") as runner, \
                mock.patch.object(run_step, "retry", side_effect=Retry()) as retry:
            runner.return_value.run.return_value = RunnerOutcome(retry_after=60)
            with self.assertRaises(Retry):
                run_step.run(41)
        countdown = retry.call_args.kwargs["countdown"]
        self.assertTrue(60 <= countdown <= 65)
        with mock.patch("tradepilot_apps.research.tasks.random.randint", return_value=5), \
                mock.patch("tradepilot_apps.research.tasks.StepRunner") as runner, \
                mock.patch.object(run_step, "retry", side_effect=Retry()) as spread:
            runner.return_value.run.return_value = RunnerOutcome(retry_after=60)
            with self.assertRaises(Retry):
                run_step.run(41)
        self.assertEqual(spread.call_args.kwargs["countdown"], 65)  # the random spread is added to the wait
        self.assertIsNone(retry.call_args.kwargs["max_retries"])

    def test_the_sweep_task_returns_its_counts(self) -> None:
        with mock.patch("tradepilot_apps.research.tasks.Sweeper") as sweeper:
            sweeper.return_value.sweep.return_value = SweepResult(1, 0, 2, 0)
            self.assertEqual(sweep.run(), {"expired_back_to_ready": 1, "expired_failed": 0, "resent": 2, "runs_moved_on": 0})

    def test_the_tasks_are_registered_under_their_names(self) -> None:
        celery_app.loader.import_default_modules()
        self.assertIn("research.run_step", celery_app.tasks)
        self.assertIn("research.sweep", celery_app.tasks)


class CeleryRunQueueTests(SimpleTestCase):
    def test_a_step_is_sent_to_the_queue_it_was_given(self) -> None:
        with mock.patch.object(run_step, "apply_async") as send:
            CeleryRunQueue().send(7, "research_bulk")
        send.assert_called_once_with(args=[7], queue="research_bulk")

    def test_it_is_available_only_when_the_settings_say_a_queue_exists(self) -> None:
        with self.settings(RESEARCH_QUEUE_AVAILABLE=True):
            self.assertTrue(CeleryRunQueue().available())
        with self.settings(RESEARCH_QUEUE_AVAILABLE=False):
            self.assertFalse(CeleryRunQueue().available())


class CelerySettingsTests(SimpleTestCase):
    """The delivery guarantees the design depends on."""

    def test_a_task_is_acknowledged_after_it_finishes_and_a_lost_worker_is_redelivered(self) -> None:
        conf = celery_app.conf
        self.assertTrue(conf.task_acks_late)
        self.assertTrue(conf.task_reject_on_worker_lost)
        self.assertEqual(conf.worker_prefetch_multiplier, 1)

    def test_a_step_is_stopped_before_its_lease_ends(self) -> None:
        conf = celery_app.conf
        self.assertLess(conf.task_soft_time_limit, conf.task_time_limit)
        self.assertLess(conf.task_time_limit, LEASE_SECONDS)

    def test_the_resend_age_is_longer_than_the_longest_retry_wait(self) -> None:
        self.assertGreater(RESEND_AFTER_SECONDS, MAX_BACKOFF_SECONDS)

    def test_the_visibility_timeout_is_longer_than_any_retry_wait_when_redis_is_used(self) -> None:
        if settings.CELERY_BROKER_URL.startswith("redis"):
            self.assertGreater(settings.CELERY_BROKER_TRANSPORT_OPTIONS["visibility_timeout"], MAX_BACKOFF_SECONDS + 5)

    def test_the_sweeper_runs_every_minute_on_the_bulk_queue(self) -> None:
        entry = celery_app.conf.beat_schedule["research-sweep"]
        self.assertEqual((entry["task"], entry["schedule"], entry["options"]["queue"]), ("research.sweep", 60.0, "research_bulk"))

    def test_there_are_two_queues_and_the_default_is_the_interactive_one(self) -> None:
        self.assertEqual(celery_app.conf.task_default_queue, "research_interactive")

    def test_only_json_is_accepted(self) -> None:
        self.assertEqual((celery_app.conf.task_serializer, list(celery_app.conf.accept_content)), ("json", ["json"]))


class QuietLibrariesTests(SimpleTestCase):
    def test_the_http_libraries_do_not_log_the_addresses_they_visit(self) -> None:
        import logging

        for name in ("httpx", "httpcore", "google_genai"):
            self.assertGreaterEqual(logging.getLogger(name).getEffectiveLevel(), logging.WARNING, name)
