"""Persist structured, redacted M3 telemetry through the existing M2 trace store."""

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from services.orchestrator.ports import RunStore
from services.orchestrator.retry import AttemptObservation
from shared.schemas.runs import (
    DownstreamAttempt,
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
    attempts: list[AttemptObservation] = field(default_factory=list)
    downstream: list[DownstreamAttempt] = field(default_factory=list)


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
        blocked_injections: int | None = None,
        usage_incomplete: bool = False,
        tokens_measured: bool | None = None,
        cost_measured: bool | None = None,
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
            retries=max(0, len(timing.attempts) - 1) if timing else 0,
            timed_out_attempts=(
                sum(isinstance(a.error, TimeoutError) for a in timing.attempts) if timing else 0
            ),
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
            blocked_injections=blocked_injections,
            usage_incomplete=usage_incomplete,
            tokens_measured=tokens_measured,
            cost_measured=cost_measured,
            cache_hit=cache == TraceCache.HIT,
            cache_status=cache,
            error=error,
            error_category=error,
            ts=finished_at,
        )
        step = await asyncio.to_thread(self._runs.append_trace, record)
        if timing is not None and step is not None:
            for attempt in timing.attempts:
                await self._append_attempt(record, step, attempt)
            for number, detail in enumerate(
                sorted(timing.downstream, key=lambda item: item.started_at), 1
            ):
                category = {
                    TraceOutcome.SUCCEEDED: None,
                    TraceOutcome.TIMED_OUT: "timed_out",
                    TraceOutcome.CANCELLED: "interrupted",
                    TraceOutcome.FAILED: "dependency_failed",
                }[detail.outcome]
                child = TraceRecord(
                    run_id=self._run_id,
                    trace_id=self._run_id,
                    step_id=1,
                    parent_step=step,
                    agent=agent,
                    kind=TraceKind.TOOL_CALL,
                    module=detail.module,
                    operation=detail.operation,
                    outcome=detail.outcome,
                    attempt=number,
                    latency_ms=detail.latency_ms,
                    started_at=detail.started_at,
                    finished_at=detail.finished_at,
                    ts=detail.finished_at,
                    model=detail.model,
                    fallback_used=detail.fallback_used,
                    error=category,
                    error_category=category,
                    attempt_tokens_in=detail.tokens_in,
                    attempt_tokens_out=detail.tokens_out,
                    attempt_cost_usd=detail.cost_usd,
                )
                await asyncio.to_thread(self._runs.append_trace, child)
        return step

    async def _append_attempt(
        self,
        parent: TraceRecord,
        step: int,
        attempt: AttemptObservation,
    ) -> None:
        outcome, category = attempt_outcome(attempt.error)
        record = TraceRecord(
            run_id=self._run_id,
            trace_id=self._run_id,
            step_id=1,
            parent_step=step,
            agent=parent.agent,
            kind=TraceKind.TOOL_CALL,
            module=parent.module,
            operation="dependency_attempt",
            tool=parent.tool,
            attempt=attempt.number,
            started_at=attempt.started_at,
            finished_at=attempt.finished_at,
            ts=attempt.finished_at,
            latency_ms=attempt.latency_ms,
            outcome=outcome,
            error=category,
            error_category=category,
        )
        await asyncio.to_thread(self._runs.append_trace, record)


def attempt_outcome(error: BaseException | None) -> tuple[TraceOutcome, str | None]:
    if error is None:
        return TraceOutcome.SUCCEEDED, None
    if isinstance(error, TimeoutError):
        return TraceOutcome.TIMED_OUT, "timed_out"
    if isinstance(error, asyncio.CancelledError):
        return TraceOutcome.CANCELLED, "interrupted"
    return TraceOutcome.FAILED, "dependency_failed"
