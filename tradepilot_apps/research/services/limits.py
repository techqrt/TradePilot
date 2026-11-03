import threading
import time
from abc import ABC, abstractmethod

import redis

from tradepilot.config import configurations

FAILURE_OUTCOMES = ("RATE_LIMITED", "UNAVAILABLE", "ERROR")


class SharedStore(ABC):
    """The few counters the workers share. Redis in production; one process's memory when there is no Redis (development)."""

    @abstractmethod
    def incr(self, key: str, ttl_seconds: int) -> int:
        """Adds one and returns the new count; the key expires `ttl_seconds` after it was first created."""

    @abstractmethod
    def set(self, key: str, value: int, ttl_seconds: int) -> None: ...

    @abstractmethod
    def ttl(self, key: str) -> int:
        """Seconds left before the key expires, 0 when it does not exist."""

    @abstractmethod
    def delete(self, key: str) -> None: ...


class RedisStore(SharedStore):
    def __init__(self, client: redis.Redis) -> None:
        self._client = client

    def incr(self, key: str, ttl_seconds: int) -> int:
        count = self._client.incr(key)
        if count == 1:
            self._client.expire(key, ttl_seconds)
        return int(count)

    def set(self, key: str, value: int, ttl_seconds: int) -> None:
        self._client.set(key, value, ex=ttl_seconds)

    def ttl(self, key: str) -> int:
        left = self._client.ttl(key)
        return max(int(left), 0) if left is not None else 0

    def delete(self, key: str) -> None:
        self._client.delete(key)


class LocalStore(SharedStore):
    """Counters in this process only. Correct for one process; with several workers each counts alone, so production
    must set REDIS_URL."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._data: dict[str, tuple[int, float]] = {}

    def _alive(self, key: str) -> tuple[int, float] | None:
        entry = self._data.get(key)
        if entry is not None and entry[1] <= time.monotonic():
            del self._data[key]
            return None
        return entry

    def incr(self, key: str, ttl_seconds: int) -> int:
        with self._lock:
            entry = self._alive(key)
            count, expires = (entry[0] + 1, entry[1]) if entry else (1, time.monotonic() + ttl_seconds)
            self._data[key] = (count, expires)
            return count

    def set(self, key: str, value: int, ttl_seconds: int) -> None:
        with self._lock:
            self._data[key] = (value, time.monotonic() + ttl_seconds)

    def ttl(self, key: str) -> int:
        with self._lock:
            entry = self._alive(key)
            return max(int(entry[1] - time.monotonic() + 0.999), 0) if entry else 0

    def delete(self, key: str) -> None:
        with self._lock:
            self._data.pop(key, None)


_local_store = LocalStore()


def default_store() -> SharedStore:
    url = configurations.redis_url.reveal()
    if url:
        return RedisStore(redis.Redis.from_url(url, decode_responses=True, socket_timeout=2, socket_connect_timeout=2))
    return _local_store


class ProviderGuard:
    """What stands between the workers and Gemini, shared by every worker through the store:
    - a per-minute ceiling on calls (set below the project's real limit, GEMINI_MAX_CALLS_PER_MINUTE);
    - a circuit breaker: after `threshold` failures in a row-ish window the guard says 'wait' for `open_seconds`, so an
      outage or a quota problem is not hammered by every worker."""

    def __init__(
        self, store: SharedStore, max_per_minute: int, threshold: int = 5, open_seconds: int = 60,
        prefix: str = "research:gemini", clock=time.time,
    ) -> None:
        self._store, self._max, self._threshold, self._open = store, max_per_minute, threshold, open_seconds
        self._prefix, self._clock = prefix, clock

    def seconds_to_wait(self) -> int:
        """0 when a call may go ahead (and the call is counted), else the seconds to wait before asking again."""
        left = self._store.ttl(f"{self._prefix}:breaker")
        if left:
            return left
        moment = self._clock()
        window = int(moment // 60)
        if self._store.incr(f"{self._prefix}:rpm:{window}", 120) > self._max:
            return max(int((window + 1) * 60 - moment) + 1, 1)
        return 0

    def record(self, outcome: str) -> None:
        failures = f"{self._prefix}:failures"
        if outcome in FAILURE_OUTCOMES:
            if self._store.incr(failures, 60) >= self._threshold:
                self._store.set(f"{self._prefix}:breaker", 1, self._open)
                self._store.delete(failures)
        else:
            self._store.delete(failures)


def default_guard() -> ProviderGuard:
    return ProviderGuard(default_store(), configurations.gemini_max_calls_per_minute)
