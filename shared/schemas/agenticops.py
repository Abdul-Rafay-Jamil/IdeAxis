"""Owner-facing AgenticOps projections. Legacy trace text is never serialized here."""

from typing import Literal

from pydantic import AwareDatetime

from shared.schemas.approvals import BudgetRead
from shared.schemas.common import (
    CitationId,
    Contract,
    Count,
    Identifier,
    NonNegative,
    PositiveInt,
    V1Contract,
    VersionTag,
)
from shared.schemas.runs import RunState, TraceCache, TraceKind, TraceModule, TraceOutcome, Workflow


class RunSummary(Contract):
    run_id: Identifier
    idea_id: Identifier | None
    idea_version: PositiveInt | None
    workflow: Workflow
    status: RunState
    created_at: AwareDatetime
    updated_at: AwareDatetime
    elapsed_ms: Count | None


class RunPage(V1Contract):
    items: list[RunSummary]
    next_offset: Count | None


class TraceStep(Contract):
    trace_id: Identifier | None
    step_id: PositiveInt
    parent_step: PositiveInt | None
    kind: TraceKind
    agent: Identifier | None
    module: TraceModule | None
    operation: Identifier | None
    started_at: AwareDatetime | None
    finished_at: AwareDatetime
    latency_ms: Count
    outcome: TraceOutcome | None
    retries: Count
    timed_out_attempts: Count | None
    cache_status: TraceCache | None
    error_category: Identifier | None
    model: VersionTag | None
    prompt_version: VersionTag | None
    rubrics_version: VersionTag | None
    config_version: VersionTag | None
    engine_version: VersionTag | None
    evidence_ids: list[CitationId] | None
    tokens_in: Count | None
    tokens_out: Count | None
    cost_usd: NonNegative | None
    calls: Count | None
    pages: Count | None
    steps: Count | None
    model_calls: Count | None
    fallback_count: Count | None
    attempt: PositiveInt | None
    fallback_used: bool | None
    usage_incomplete: bool


class TracePage(V1Contract):
    run: RunSummary
    items: list[TraceStep]
    next_after: PositiveInt | None


class Measurement[T](Contract):
    total: T | None
    measured: Count
    unmeasured: Count
    partial: Count = 0


class Consumption(Contract):
    tokens_in: Measurement[Count]
    tokens_out: Measurement[Count]
    model_calls: Measurement[Count]
    pages: Measurement[Count]
    calls: Measurement[Count]
    steps: Measurement[Count]
    cost_usd: Measurement[NonNegative]


class OperationCounts(Contract):
    succeeded: Count = 0
    failed: Count = 0
    timed_out: Count = 0
    cancelled: Count = 0
    unknown: Count = 0


class OperationalMetrics(V1Contract):
    runs: dict[RunState, int]
    operations: OperationCounts
    attempts: OperationCounts
    cache_hits: Count
    cache_misses: Count
    cache_invalid: Count
    cache_hit_rate: NonNegative | None
    fallbacks: Measurement[Count]
    usage: Consumption
    duration_ms: Measurement[Count]
    blocked_injections: Measurement[Count] = Measurement[Count](
        total=None, measured=0, unmeasured=0
    )
    approval_decisions: dict[Literal["approved", "declined"], Count] = {}
    agent_latency_ms: dict[Identifier, Measurement[Count]] = {}
    cost_per_verdict_usd: NonNegative | None = None
    costed_verdicts: Count = 0
    completed_validate: Count = 0


class RunMetrics(V1Contract):
    run: RunSummary
    metrics: OperationalMetrics


class RunTelemetry(V1Contract):
    trace: TracePage
    usage: Consumption
    budget: BudgetRead | None
