"""Read projections and aggregation over M2's existing run and trace rows."""

from collections import Counter, defaultdict
from decimal import Decimal

from services.profile.repositories import RunRepository
from shared.errors import NotFound
from shared.run_states import TERMINAL_STATES
from shared.schemas.agenticops import (
    Consumption,
    Measurement,
    OperationalMetrics,
    OperationCounts,
    RunMetrics,
    RunPage,
    RunSummary,
    TracePage,
    TraceStep,
)
from shared.schemas.internal import RunRecord
from shared.schemas.runs import RunState, TraceCache, TraceKind, TraceOutcome, TraceRecord, Workflow

_ERROR_CATEGORIES = {
    "budget_exceeded",
    "approval_unavailable",
    "approval_declined",
    "approval_expired",
    "approval_configuration_changed",
    "dependency_failed",
    "evidence_unavailable",
    "evidence_mode_mismatch",
    "interrupted",
    "internal_error",
    "invalid_output",
    "invalid_verdict_request",
    "rejected",
    "scorer_invalid_output",
    "scorer_timeout",
    "scorer_unavailable",
    "timed_out",
    "unavailable",
    "verdict_mismatch",
    "verdict_rejected",
    "verdict_unavailable",
}


def summary(run: RunRecord) -> RunSummary:
    return RunSummary(
        run_id=run.id,
        idea_id=run.idea_id,
        idea_version=run.idea_version,
        workflow=run.workflow,
        status=run.status,
        created_at=run.created_at,
        updated_at=run.updated_at,
        elapsed_ms=(
            max(0, round((run.updated_at - run.created_at).total_seconds() * 1000))
            if run.status in TERMINAL_STATES
            else None
        ),
    )


def project(record: TraceRecord) -> TraceStep:
    measured_tokens = record.tokens_measured is not False and (
        record.model_calls is not None
        or (record.trace_id is None and (record.tokens_in > 0 or record.tokens_out > 0))
    )
    measured_cost = record.cost_measured is not False and (
        record.model_calls is not None or record.cost_usd > 0
    )
    return TraceStep(
        trace_id=record.trace_id,
        step_id=record.step_id,
        parent_step=record.parent_step,
        kind=record.kind,
        agent=record.agent if record.trace_id else None,
        module=record.module,
        operation=record.operation,
        started_at=record.started_at,
        finished_at=record.finished_at or record.ts,
        latency_ms=record.latency_ms,
        outcome=record.outcome,
        retries=record.retries,
        timed_out_attempts=record.timed_out_attempts,
        cache_status=record.cache_status or (TraceCache.HIT if record.cache_hit else None),
        error_category=record.error_category
        if record.error_category in _ERROR_CATEGORIES
        else None,
        model=record.model if record.trace_id else None,
        prompt_version=record.prompt_version,
        rubrics_version=record.rubrics_version,
        config_version=record.config_version,
        engine_version=record.engine_version,
        evidence_ids=record.evidence_ids,
        tokens_in=record.attempt_tokens_in
        if record.attempt
        else (record.tokens_in if measured_tokens else None),
        tokens_out=record.attempt_tokens_out
        if record.attempt
        else (record.tokens_out if measured_tokens else None),
        cost_usd=record.attempt_cost_usd
        if record.attempt
        else (record.cost_usd if measured_cost else None),
        calls=record.calls,
        pages=record.pages,
        steps=record.steps,
        model_calls=record.model_calls,
        fallback_count=record.fallback_count,
        attempt=record.attempt,
        fallback_used=record.fallback_used,
        usage_incomplete=record.usage_incomplete,
    )


def counts(records: list[TraceRecord]) -> OperationCounts:
    outcomes = Counter(record.outcome for record in records)
    return OperationCounts(
        succeeded=outcomes[TraceOutcome.SUCCEEDED],
        failed=outcomes[TraceOutcome.FAILED],
        timed_out=outcomes[TraceOutcome.TIMED_OUT],
        cancelled=outcomes[TraceOutcome.CANCELLED],
        unknown=outcomes[None],
    )


def integer(values: list[int | None], partial: int = 0) -> Measurement[int]:
    known = [v for v in values if v is not None]
    return Measurement[int](
        total=sum(known) if known else None,
        measured=len(known),
        unmeasured=len(values) - len(known),
        partial=partial,
    )


def aggregate(runs: list[RunSummary], records: list[TraceRecord]) -> OperationalMetrics:
    operations = [row for row in records if row.attempt is None]
    attempts = [row for row in records if row.attempt is not None]
    scores = [
        project(row)
        for row in operations
        if row.operation == "score_dimensions"
        or (row.trace_id is None and row.kind == TraceKind.LLM_CALL)
    ]
    cache = Counter(project(row).cache_status for row in operations)
    cache_total = cache[TraceCache.HIT] + cache[TraceCache.MISS] + cache[TraceCache.INVALID]
    money = [
        project(row)
        for row in operations
        if row.operation == "score_dimensions" or row.cost_usd > 0
    ]
    costs = [row.cost_usd for row in money if row.cost_usd is not None]
    scoring_by_run: dict[str, list[TraceStep]] = defaultdict(list)
    agent_latency: dict[str, list[int | None]] = defaultdict(list)
    for row in operations:
        if row.operation == "score_dimensions":
            step = project(row)
            scoring_by_run[row.run_id].append(step)
            if step.agent is not None:
                agent_latency[step.agent].append(step.latency_ms)
    completed = [
        run
        for run in runs
        if run.workflow == Workflow.VALIDATE and run.status == RunState.SUCCEEDED
    ]
    verdict_costs = []
    for run in completed:
        measured = scoring_by_run[run.run_id]
        values = [Decimal(str(step.cost_usd)) for step in measured if step.cost_usd is not None]
        if (
            measured
            and len(values) == len(measured)
            and not any(step.usage_incomplete for step in measured)
        ):
            verdict_costs.append(sum(values, Decimal(0)))
    decisions = Counter(row.operation for row in operations)
    return OperationalMetrics(
        runs=dict(Counter(run.status for run in runs)),
        operations=counts(operations),
        attempts=counts(attempts),
        cache_hits=cache[TraceCache.HIT],
        cache_misses=cache[TraceCache.MISS],
        cache_invalid=cache[TraceCache.INVALID],
        cache_hit_rate=cache[TraceCache.HIT] / cache_total if cache_total else None,
        fallbacks=integer(
            [row.fallback_count for row in scores],
            sum(row.usage_incomplete and row.fallback_count is not None for row in scores),
        ),
        duration_ms=integer([run.elapsed_ms for run in runs]),
        blocked_injections=integer(
            [
                row.blocked_injections
                for row in operations
                if row.operation == "scorer_injection_filter"
            ]
        ),
        approval_decisions={
            "approved": decisions["approval_approved"] + decisions["discovery_approved"],
            "declined": decisions["approval_declined"] + decisions["discovery_declined"],
        },
        agent_latency_ms={agent: integer(values) for agent, values in agent_latency.items()},
        completed_validate=len(completed),
        costed_verdicts=len(verdict_costs),
        cost_per_verdict_usd=float(sum(verdict_costs) / len(verdict_costs))
        if verdict_costs
        else None,
        usage=Consumption(
            tokens_in=integer(
                [row.tokens_in for row in scores],
                sum(row.usage_incomplete and row.tokens_in is not None for row in scores),
            ),
            tokens_out=integer(
                [row.tokens_out for row in scores],
                sum(row.usage_incomplete and row.tokens_out is not None for row in scores),
            ),
            model_calls=integer(
                [row.model_calls for row in scores],
                sum(row.usage_incomplete and row.model_calls is not None for row in scores),
            ),
            pages=integer(
                [row.pages for row in operations if row.operation == "retrieve_evidence"]
            ),
            calls=integer([row.calls for row in operations if row.steps or row.calls is not None]),
            steps=integer([row.steps for row in operations if row.steps or row.calls is not None]),
            cost_usd=Measurement[float](
                total=float(sum(Decimal(str(value)) for value in costs)) if costs else None,
                measured=len(costs),
                unmeasured=len(money) - len(costs),
                partial=sum(row.usage_incomplete and row.cost_usd is not None for row in money),
            ),
        ),
    )


class AgenticOpsReads:
    def __init__(self, runs: RunRepository) -> None:
        self._runs = runs

    def list_runs(self, user_id: str, limit: int, offset: int) -> RunPage:
        rows = self._runs.list_for_user(user_id, limit + 1, offset)
        return RunPage(
            items=[summary(row) for row in rows[:limit]],
            next_offset=offset + limit if len(rows) > limit else None,
        )

    def trace(self, user_id: str, run_id: str, after: int, limit: int) -> TracePage:
        run = self._owned_run(user_id, run_id)
        rows = self._runs.traces(run_id, after=after, limit=limit + 1)
        return TracePage(
            run=summary(run),
            items=[project(row) for row in rows[:limit]],
            next_after=rows[limit - 1].step_id if len(rows) > limit else None,
        )

    def metrics(self, user_id: str, run_id: str) -> RunMetrics:
        run = summary(self._owned_run(user_id, run_id))
        return RunMetrics(run=run, metrics=aggregate([run], self._runs.traces(run_id)))

    def recent_metrics(self, user_id: str, limit: int) -> OperationalMetrics:
        runs = [summary(row) for row in self._runs.list_for_user(user_id, limit, 0)]
        return aggregate(runs, self._runs.traces_for_runs([run.run_id for run in runs]))

    def _owned_run(self, user_id: str, run_id: str) -> RunRecord:
        run = self._runs.get(run_id, user_id)
        if run is None:
            raise NotFound
        return run
