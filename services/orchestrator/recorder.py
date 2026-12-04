"""Run-scoped progress events and trace records (initial M13 foundation).

Only fixed descriptions, counts, identifiers and a short idea-text digest are recorded.
Idea text, credentials, tokens and personal data never enter events or traces.
"""

import asyncio
import hashlib
from collections.abc import Callable
from datetime import UTC, datetime

from services.orchestrator.ports import RunStore
from shared.schemas.runs import ProgressKind, TraceKind, TraceRecord


def digest(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()[:16]


class RunRecorder:
    def __init__(
        self,
        runs: RunStore,
        run_id: str,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._runs = runs
        self._run_id = run_id
        self._clock = clock

    async def event(
        self,
        kind: ProgressKind,
        message: str,
        *,
        agent: str | None = None,
        tool: str | None = None,
    ) -> None:
        await asyncio.to_thread(
            self._runs.append_event, self._run_id, kind, message, agent=agent, tool=tool
        )

    async def trace(
        self,
        agent: str,
        kind: TraceKind,
        *,
        tool: str | None = None,
        input_summary: str | None = None,
        output_summary: str | None = None,
        latency_ms: int,
        retries: int = 0,
        model: str | None = None,
        cache_hit: bool = False,
        error: str | None = None,
        tokens_in: int = 0,
        tokens_out: int = 0,
        cost_usd: float = 0.0,
    ) -> None:
        record = TraceRecord(
            run_id=self._run_id,
            step_id=1,  # replaced by the repository's per-run sequence
            agent=agent,
            kind=kind,
            tool=tool,
            input=input_summary,
            output=output_summary,
            latency_ms=latency_ms,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=cost_usd,
            retries=retries,
            model=model,
            cache_hit=cache_hit,
            error=error,
            ts=self._clock(),
        )
        await asyncio.to_thread(self._runs.append_trace, record)
