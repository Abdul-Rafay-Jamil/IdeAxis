"""Store minimal, expiring replay bundles in M2's existing database boundary."""

from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from services.profile.models import ReplayRow, RunRow, TraceRow
from shared.schemas.replay import (
    MAX_REPLAY_BYTES,
    ReplayBundle,
    ReplayDecision,
    ReplayInputs,
    ReplayObservation,
    ReplayRecord,
    ReplayRules,
)
from shared.schemas.runs import TraceRecord
from shared.schemas.verdict import Verdict

RETENTION = timedelta(days=7)
MAX_OBSERVATIONS = 256

_OPERATIONS = {
    "validate_started",
    "validate_finished",
    "load_run_inputs",
    "scorer_identity",
    "scoring_cache_lookup",
    "clarification_required",
    "approval_required",
    "approval_approved",
    "approval_consumed",
    "approval_declined",
    "approval_expired",
    "approval_configuration_changed",
    "retrieve_evidence",
    "score_dimensions",
    "prepare_verdict",
    "compute_verdict",
    "dependency_attempt",
    "generate_score",
    "kb_search",
    "fetch_robots",
    "fetch_page",
}


def purge_replays(session: Session, now: datetime, limit: int = 200) -> int:
    if not 1 <= limit <= 1000:
        raise ValueError("replay cleanup batch must be between 1 and 1000")
    expired = (
        select(ReplayRow.run_id)
        .where(ReplayRow.expires_at <= now, ReplayRow.payload.is_not(None))
        .order_by(ReplayRow.expires_at, ReplayRow.run_id)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    rows = session.scalars(
        update(ReplayRow)
        .where(ReplayRow.run_id.in_(expired), ReplayRow.payload.is_not(None))
        .values(payload=None)
        .returning(ReplayRow.run_id)
    ).all()
    return len(rows)


def _observation(trace: TraceRecord) -> ReplayObservation:
    model_usage = trace.model_calls is not None
    return ReplayObservation(
        step_id=trace.step_id,
        parent_step=trace.parent_step,
        module=trace.module,
        operation=trace.operation if trace.operation in _OPERATIONS else None,
        outcome=trace.outcome,
        cache_status=trace.cache_status,
        attempt=trace.attempt,
        retries=trace.retries,
        model=trace.model,
        prompt_version=trace.prompt_version,
        config_version=trace.config_version,
        tokens_in=trace.attempt_tokens_in
        if trace.attempt
        else (trace.tokens_in if model_usage and trace.tokens_measured is not False else None),
        tokens_out=trace.attempt_tokens_out
        if trace.attempt
        else (trace.tokens_out if model_usage and trace.tokens_measured is not False else None),
        cost_usd=trace.attempt_cost_usd
        if trace.attempt
        else (trace.cost_usd if model_usage and trace.cost_measured is not False else None),
        calls=trace.calls,
        pages=trace.pages,
        steps=trace.steps,
        model_calls=trace.model_calls,
        fallbacks=trace.fallback_count,
        fallback_used=trace.fallback_used,
        usage_incomplete=trace.usage_incomplete,
    )


def record_replay(
    session: Session,
    verdict: Verdict,
    inputs: ReplayInputs,
    now: datetime,
) -> None:
    purge_replays(session, now)
    run = session.get(RunRow, verdict.run_id)
    if run is None or run.evidence_mode not in ("mock", "live"):
        return
    rows = session.scalars(
        select(TraceRow)
        .where(TraceRow.run_id == verdict.run_id)
        .order_by(TraceRow.step_id)
        .limit(MAX_OBSERVATIONS + 1)
    ).all()
    if (
        not rows
        or len(rows) > MAX_OBSERVATIONS
        or inputs.rubrics_version != verdict.versions.rubrics
    ):
        return
    try:
        observations = [_observation(TraceRecord.model_validate(row.payload)) for row in rows]
        if observations[-1].operation != "validate_finished":
            return
        expires = now + RETENTION
        record = ReplayRecord(
            source="recorded",
            original_evidence_mode="mock" if run.evidence_mode == "mock" else "live",
            run_id=verdict.run_id,
            recorded_at=now,
            expires_at=expires,
            inputs=inputs,
            rules=ReplayRules.from_verdict(verdict),
            original=ReplayDecision.from_verdict(verdict),
            observations=observations,
        )
        content = ReplayBundle.seal(record).model_dump_json()
    except ValueError:
        # Older engines or traces can finish normally without producing a replay bundle.
        return
    if len(content.encode()) <= MAX_REPLAY_BYTES:
        session.add(ReplayRow(run_id=verdict.run_id, expires_at=expires, payload=content))
