"""Read fixed aggregate report types and measure workflow drift from M2 records."""

import os
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy import and_, case, func, select
from sqlalchemy.orm import Session

from services.profile.db import create_db_engine, create_session_factory
from services.profile.models import RunRow, TraceRow, VerdictRow
from shared.drift import compare
from shared.report_files import publish, read_json
from shared.schemas.drift import (
    Baseline,
    Cohort,
    Distribution,
    DriftReport,
    EvaluationSummary,
    Measurement,
    Metric,
    Observations,
    OperatorReports,
)


def read_reports(directory: Path) -> OperatorReports:
    items: dict[str, DriftReport | EvaluationSummary | None] = {}
    for name in ("retrieval", "corpus", "workflow", "model", "ingestion_status", "evaluation"):
        path = directory / (name.replace("_", "-") + ".json")
        try:
            raw = read_json(path)
            if name == "evaluation":
                items[name] = EvaluationSummary.model_validate_json(raw)
            else:
                drift = DriftReport.model_validate_json(raw)
                if drift.identity.cohort == name or (
                    name == "ingestion_status" and drift.trigger == "ingestion"
                ):
                    items[name] = drift
        except (OSError, ValueError, ValidationError):
            items[name] = None
    return OperatorReports.model_validate(items)


def workflow_observations(
    session: Session,
    cohort_digest: str,
    days: int,
    now: datetime,
) -> Observations:
    completed = and_(
        RunRow.status.in_(("failed", "succeeded")),
        RunRow.workflow == "validate",
        RunRow.evidence_mode == "live",
        RunRow.updated_at > now - timedelta(days=days),
        RunRow.updated_at <= now,
    )
    instrumented = (
        select(TraceRow.run_id)
        .where(
            TraceRow.run_id == RunRow.id,
            TraceRow.payload["operation"].as_string() == "validate_finished",
        )
        .exists()
    )
    timed_out = (
        select(TraceRow.run_id)
        .where(
            TraceRow.run_id == RunRow.id,
            TraceRow.payload["outcome"].as_string() == "timed_out",
        )
        .exists()
    )
    total, failures, measured, timeouts = session.execute(
        select(
            func.count(),
            func.count(case((RunRow.status == "failed", 1))),
            func.count(case((instrumented, 1))),
            func.count(case((instrumented & timed_out, 1))),
        )
        .select_from(RunRow)
        .where(completed)
    ).one()
    decisions: Mapping[str, int] = dict(
        session.execute(
            select(VerdictRow.decision, func.count())
            .join(RunRow, VerdictRow.run_id == RunRow.id)
            .where(completed, RunRow.status == "succeeded")
            .group_by(VerdictRow.decision)
        ).all()
    )
    verdicts = Distribution(
        go=decisions.get("GO", 0),
        pivot=decisions.get("PIVOT", 0),
        no_go=decisions.get("NO-GO", 0),
        insufficient_evidence=decisions.get("INSUFFICIENT_EVIDENCE", 0),
    )
    verdict_count = sum(decisions.values())
    return Observations.model_validate(
        {
            "measured_at": now,
            "identity": {
                "cohort": Cohort.WORKFLOW,
                "backend": "m2",
                "dataset": cohort_digest,
                "window_days": days,
            },
            "verdicts": verdicts,
            "metrics": {
                Metric.FAILURES: Measurement(
                    value=failures / total if total else None, samples=total
                ),
                Metric.TIMEOUTS: Measurement(
                    value=timeouts / measured if measured else None, samples=measured
                ),
                Metric.VERDICTS: Measurement(samples=verdict_count),
            },
        }
    )


def report_workflow(
    output: Path,
    baseline: Baseline | None,
    cohort_digest: str,
    days: int,
) -> None:
    engine = create_db_engine(os.environ["IDEAXIS_PROFILE_DATABASE_URL"])
    try:
        with create_session_factory(engine)() as session:
            observed = workflow_observations(session, cohort_digest, days, datetime.now(UTC))
    finally:
        engine.dispose()
    publish(output, compare(observed, baseline))
