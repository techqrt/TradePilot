import time

import fakeredis
from django.test import SimpleTestCase

from tradepilot_apps.research.services.limits import LocalStore, ProviderGuard, RedisStore


def stores():
    yield "local", LocalStore()
    yield "redis", RedisStore(fakeredis.FakeRedis(decode_responses=True))


class Clock:
    def __init__(self, now: float = 600.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


class StoreTests(SimpleTestCase):
    def test_incr_counts_and_the_key_expires(self) -> None:
        for name, store in stores():
            with self.subTest(store=name):
                self.assertEqual([store.incr("k", 1), store.incr("k", 1), store.incr("k", 1)], [1, 2, 3])
                self.assertEqual(store.ttl("k"), 1)
                time.sleep(1.1)
                self.assertEqual((store.ttl("k"), store.incr("k", 5)), (0, 1))

    def test_set_delete_and_a_missing_key(self) -> None:
        for name, store in stores():
            with self.subTest(store=name):
                self.assertEqual(store.ttl("nothing"), 0)
                store.set("k", 1, 30)
                self.assertTrue(0 < store.ttl("k") <= 30)
                store.delete("k")
                self.assertEqual(store.ttl("k"), 0)


class ProviderGuardTests(SimpleTestCase):
    def guard(self, store, clock, **options) -> ProviderGuard:
        return ProviderGuard(store, options.pop("max_per_minute", 3), clock=clock, **options)

    def test_calls_over_the_ceiling_wait_for_the_next_minute(self) -> None:
        for name, store in stores():
            with self.subTest(store=name):
                clock = Clock(600.0)  # exactly on a minute boundary
                guard = self.guard(store, clock)
                self.assertEqual([guard.seconds_to_wait() for _ in range(3)], [0, 0, 0])
                clock.now = 630.0
                self.assertEqual(guard.seconds_to_wait(), 31)  # 30 s left in the window, plus one
                clock.now = 660.5  # next window: counting starts again
                self.assertEqual(guard.seconds_to_wait(), 0)

    def test_the_ceiling_is_shared_by_every_worker_using_the_same_store(self) -> None:
        for name, store in stores():
            with self.subTest(store=name):
                clock = Clock(600.0)
                one, two = self.guard(store, clock), self.guard(store, clock)
                self.assertEqual([one.seconds_to_wait(), two.seconds_to_wait(), one.seconds_to_wait()], [0, 0, 0])
                self.assertGreater(two.seconds_to_wait(), 0)  # the fourth call, from the other worker, is held back

    def test_repeated_failures_open_the_breaker_for_everyone(self) -> None:
        for name, store in stores():
            with self.subTest(store=name):
                clock = Clock(600.0)
                guard = self.guard(store, clock, max_per_minute=1000, threshold=3, open_seconds=30)
                for outcome in ("RATE_LIMITED", "UNAVAILABLE", "ERROR"):
                    self.assertEqual(guard.seconds_to_wait(), 0)
                    guard.record(outcome)
                other_worker = self.guard(store, clock, max_per_minute=1000, threshold=3, open_seconds=30)
                self.assertTrue(0 < other_worker.seconds_to_wait() <= 30)

    def test_a_success_between_failures_resets_the_count(self) -> None:
        for name, store in stores():
            with self.subTest(store=name):
                guard = self.guard(store, Clock(), max_per_minute=1000, threshold=3)
                for outcome in ("ERROR", "ERROR", "FOUND", "ERROR", "ERROR"):
                    guard.record(outcome)
                self.assertEqual(guard.seconds_to_wait(), 0)

    def test_no_match_is_not_a_failure(self) -> None:
        for name, store in stores():
            with self.subTest(store=name):
                guard = self.guard(store, Clock(), max_per_minute=1000, threshold=2)
                for _ in range(5):
                    guard.record("NO_MATCH")
                self.assertEqual(guard.seconds_to_wait(), 0)

    def test_the_breaker_closes_by_itself(self) -> None:
        store = LocalStore()
        guard = self.guard(store, Clock(), max_per_minute=1000, threshold=1, open_seconds=1)
        guard.record("ERROR")
        self.assertGreater(guard.seconds_to_wait(), 0)
        time.sleep(1.1)
        self.assertEqual(guard.seconds_to_wait(), 0)
