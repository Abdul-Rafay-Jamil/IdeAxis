"""Persist structured, redacted M3 telemetry through the existing M2 trace store."""

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from services.orchestrator.ports import RunStore
from shared.schemas.runs import (
    ProgressKind,
    TraceCache,
    TraceKind,
    TraceModule,
    TraceOutcome,
    TraceRecord,
)


@dataclass
class StepTiming:
    started_at: datetime
    monotonic_start: float
    retries: int = 0
    timed_out_attempts: int = 0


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
        self.root_step: int | None = None

    def start(self) -> StepTiming:
        return StepTiming(self._clock(), time.perf_counter())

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
        operation: str,
        *,
        timing: StepTiming | None = None,
        module: TraceModule = TraceModule.ORCHESTRATOR,
        tool: str | None = None,
        summary: str | None = None,
        model: str | None = None,
        models: list[str] | None = None,
        cache: TraceCache | None = None,
        error: str | None = None,
        outcome: TraceOutcome = TraceOutcome.SUCCEEDED,
        evidence_ids: list[str] | None = None,
        prompt_version: str | None = None,
        rubrics_version: str | None = None,
        rubric_versions: list[str] | None = None,
        config_version: str | None = None,
        engine_version: str | None = None,
        tokens_in: int = 0,
        tokens_out: int = 0,
        cost_usd: float = 0.0,
        calls: int | None = None,
        model_calls: int | None = None,
        pages: int | None = None,
        steps: int = 0,
        fallback_count: int | None = None,
    ) -> int | None:
        finished_at = self._clock()
        record = TraceRecord(
            run_id=self._run_id,
            trace_id=self._run_id,
            step_id=1,  # M2 assigns the persisted per-run sequence.
            parent_step=self.root_step,
            agent=agent,
            kind=kind,
            module=module,
            operation=operation,
            tool=tool,
            output=summary,
            started_at=min(timing.started_at, finished_at) if timing else finished_at,
            finished_at=finished_at,
            latency_ms=round((time.perf_counter() - timing.monotonic_start) * 1000)
            if timing
            else 0,
            outcome=outcome,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=cost_usd,
            retries=timing.retries if timing else 0,
            timed_out_attempts=(timing.timed_out_attempts if timing else 0)
            + int(outcome == TraceOutcome.TIMED_OUT),
            model=model,
            models=models,
            prompt_version=prompt_version,
            rubrics_version=rubrics_version,
            rubric_versions=rubric_versions,
            config_version=config_version,
            engine_version=engine_version,
            evidence_ids=evidence_ids,
            calls=calls,
            model_calls=model_calls,
            pages=pages,
            steps=steps,
            fallback_count=fallback_count,
            cache_hit=cache == TraceCache.HIT,
            cache_status=cache,
            error=error,
            error_category=error,
            ts=finished_at,
        )
        return await asyncio.to_thread(self._runs.append_trace, record)
