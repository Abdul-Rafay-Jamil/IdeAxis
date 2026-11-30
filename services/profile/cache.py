"""Cache and counter port with Redis and in-memory adapters.

The cache is an optimisation, never the source of truth: adapter failures degrade to misses.
"""

import hashlib
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from time import monotonic
from typing import Protocol

import redis

logger = logging.getLogger("ideaxis.gateway")

KEY_VERSION = "v1"


class Cache(Protocol):
    def get(self, key: str) -> str | None: ...
    def set(self, key: str, value: str, ttl_seconds: int) -> None: ...
    def incr(self, key: str, ttl_seconds: int) -> int:
        """Atomically count in a fixed window that starts at the first increment."""
        ...

    def ping(self) -> bool: ...


class InMemoryCache:
    """Single-process cache for tests and local development only."""

    def __init__(self, clock: Callable[[], float] = monotonic) -> None:
        self._clock = clock
        self._data: dict[str, tuple[str | int, float]] = {}
        self._lock = threading.Lock()

    def get(self, key: str) -> str | None:
        with self._lock:
            entry = self._live(key)
            return str(entry[0]) if entry else None

    def set(self, key: str, value: str, ttl_seconds: int) -> None:
        with self._lock:
            self._data[key] = (value, self._clock() + ttl_seconds)

    def incr(self, key: str, ttl_seconds: int) -> int:
        with self._lock:
            entry = self._live(key)
            if entry is None:
                self._data[key] = (1, self._clock() + ttl_seconds)
                return 1
            count = int(entry[0]) + 1
            self._data[key] = (count, entry[1])
            return count

    def ping(self) -> bool:
        return True

    def _live(self, key: str) -> tuple[str | int, float] | None:
        entry = self._data.get(key)
        if entry is not None and entry[1] <= self._clock():
            del self._data[key]
            return None
        return entry


class RedisCache:
    def __init__(self, client: "redis.Redis") -> None:
        self._client = client

    @classmethod
    def from_url(cls, url: str) -> "RedisCache":
        client: redis.Redis = redis.Redis.from_url(
            url, decode_responses=True, socket_timeout=2, socket_connect_timeout=2
        )
        return cls(client)

    def get(self, key: str) -> str | None:
        value = self._client.get(key)
        return value if isinstance(value, str) else None

    def set(self, key: str, value: str, ttl_seconds: int) -> None:
        self._client.set(key, value, ex=ttl_seconds)

    def incr(self, key: str, ttl_seconds: int) -> int:
        count = int(self._client.incr(key))
        if count == 1:
            self._client.expire(key, ttl_seconds)
        return count

    def ping(self) -> bool:
        return bool(self._client.ping())


@dataclass(frozen=True)
class CacheStats:
    hits: int
    misses: int
    errors: int


class ObservableCache:
    """Counts hits, misses and adapter errors and treats adapter failures as misses."""

    def __init__(self, inner: Cache) -> None:
        self._inner = inner
        self._hits = 0
        self._misses = 0
        self._errors = 0
        self._lock = threading.Lock()

    @property
    def stats(self) -> CacheStats:
        with self._lock:
            return CacheStats(self._hits, self._misses, self._errors)

    def get(self, key: str) -> str | None:
        try:
            value = self._inner.get(key)
        except redis.RedisError:
            self._count(errors=1)
            logger.warning("cache_error", extra={"fields": {"operation": "get"}})
            return None
        self._count(hits=int(value is not None), misses=int(value is None))
        return value

    def set(self, key: str, value: str, ttl_seconds: int) -> None:
        try:
            self._inner.set(key, value, ttl_seconds)
        except redis.RedisError:
            self._count(errors=1)
            logger.warning("cache_error", extra={"fields": {"operation": "set"}})

    def incr(self, key: str, ttl_seconds: int) -> int:
        return self._inner.incr(key, ttl_seconds)

    def ping(self) -> bool:
        try:
            return self._inner.ping()
        except redis.RedisError:
            return False

    def _count(self, hits: int = 0, misses: int = 0, errors: int = 0) -> None:
        with self._lock:
            self._hits += hits
            self._misses += misses
            self._errors += errors


def scoring_cache_key(
    *,
    user_id: str,
    idea_id: str,
    idea_version: int,
    profile_version: int,
    rubrics_version: str,
    evidence_provider: str,
) -> str:
    """Key for cached evidence and scorer output.

    The user id isolates tenants. Idea, profile and rubric versions invalidate the entry when
    any of them changes. Parts are hashed with a separator that identifiers cannot contain, so
    two different tuples can never produce the same key.
    """
    parts = [
        user_id,
        idea_id,
        str(idea_version),
        str(profile_version),
        rubrics_version,
        evidence_provider,
    ]
    digest = hashlib.sha256("\x1f".join(parts).encode()).hexdigest()
    return f"ideaxis:{KEY_VERSION}:scoring:{digest}"


class RateLimiter:
    """Fixed-window limiter on the cache's atomic counter, falling back to local counting."""

    def __init__(self, cache: Cache, *, clock: Callable[[], float] = monotonic) -> None:
        self._cache = cache
        self._fallback = InMemoryCache(clock)

    def allow(self, bucket: str, subject: str, limit: int, window_seconds: int) -> bool:
        key = f"ideaxis:{KEY_VERSION}:rate:{bucket}:{hashlib.sha256(subject.encode()).hexdigest()}"
        try:
            count = self._cache.incr(key, window_seconds)
        except redis.RedisError:
            logger.warning("rate_limit_cache_error", extra={"fields": {"bucket": bucket}})
            count = self._fallback.incr(key, window_seconds)
        return count <= limit
