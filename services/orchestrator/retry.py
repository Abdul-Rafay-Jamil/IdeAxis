"""Bounded timeouts and retries."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class RetryPolicy:
    attempts: int = 2
    timeout_seconds: float = 15.0
    backoff_seconds: float = 0.2

    def __post_init__(self) -> None:
        if self.attempts < 1 or self.timeout_seconds <= 0 or self.backoff_seconds < 0:
            raise ValueError("invalid retry policy")


async def call_bounded[T](
    operation: Callable[[], Awaitable[T]],
    policy: RetryPolicy,
    *,
    retry_on: tuple[type[Exception], ...],
    on_retry: Callable[[int, Exception], Awaitable[None]] | None = None,
) -> tuple[T, int]:
    """Run ``operation`` with a per-attempt timeout. Returns the value and the retries used.

    Timeouts and ``retry_on`` errors are retried up to ``policy.attempts`` total attempts.
    Any other exception propagates immediately.
    """
    catchable: tuple[type[Exception], ...] = (TimeoutError, *retry_on)
    last: Exception | None = None
    for attempt in range(1, policy.attempts + 1):
        try:
            async with asyncio.timeout(policy.timeout_seconds):
                return await operation(), attempt - 1
        except catchable as exc:
            last = exc
            if attempt == policy.attempts:
                break
            if on_retry is not None:
                await on_retry(attempt, exc)
            await asyncio.sleep(policy.backoff_seconds * 2 ** (attempt - 1))
    assert last is not None
    raise last
