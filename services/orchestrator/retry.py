"""Bounded timeouts and retries."""

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime


@dataclass(frozen=True)
class RetryPolicy:
    attempts: int = 2
    timeout_seconds: float = 15.0
    backoff_seconds: float = 0.2

    def __post_init__(self) -> None:
        if self.attempts < 1 or self.timeout_seconds <= 0 or self.backoff_seconds < 0:
            raise ValueError("invalid retry policy")


@dataclass(frozen=True)
class AttemptObservation:
    number: int
    started_at: datetime
    finished_at: datetime
    latency_ms: int
    error: BaseException | None


async def call_bounded[T](
    operation: Callable[[], Awaitable[T]],
    policy: RetryPolicy,
    *,
    retry_on: tuple[type[Exception], ...],
    before_attempt: Callable[[], Awaitable[None]] | None = None,
    on_attempt: Callable[[AttemptObservation], None] | None = None,
    on_retry: Callable[[int, Exception], Awaitable[None]] | None = None,
) -> tuple[T, int]:
    """Run ``operation`` with a per-attempt timeout. Returns the value and the retries used.

    Timeouts and ``retry_on`` errors are retried up to ``policy.attempts`` total attempts.
    Any other exception propagates immediately.
    """
    catchable: tuple[type[Exception], ...] = (TimeoutError, *retry_on)
    last: Exception | None = None
    for attempt in range(1, policy.attempts + 1):
        if before_attempt is not None:
            await before_attempt()
        start, clock = datetime.now(UTC), time.perf_counter()
        error: BaseException | None = None
        try:
            try:
                async with asyncio.timeout(policy.timeout_seconds):
                    return await operation(), attempt - 1
            except BaseException as exc:
                error = exc
                raise
            finally:
                if on_attempt is not None:
                    on_attempt(
                        AttemptObservation(
                            attempt,
                            start,
                            max(start, datetime.now(UTC)),
                            round((time.perf_counter() - clock) * 1000),
                            error,
                        )
                    )
        except catchable as exc:
            last = exc
            if attempt == policy.attempts:
                break
            if on_retry is not None:
                await on_retry(attempt, exc)
            await asyncio.sleep(policy.backoff_seconds * 2 ** (attempt - 1))
    assert last is not None
    raise last
