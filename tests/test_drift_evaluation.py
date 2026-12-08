"""Drift evaluation compares only compatible cohorts and exposes aggregate reports to operators."""

import json
import subprocess
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event
from typing import Any

import httpx2
import pytest
from fastapi.testclient import TestClient

from scripts import evaluate_agenticops
from scripts.eval_retrieval import baseline_mismatches
from services.kb import drift_eval
from services.kb.drift_eval import development_reference
from services.kb.embedding import HashingEmbedder
from services.kb.evaluation import judgment_fingerprint, load_benchmark, queries_fingerprint
from services.kb.main import KbSettings, create_app
from services.kb.pg_store import PgKnowledgeStore
from services.kb.post_eval import PostIngestionEvaluation
from services.kb.retrieval import RetrievalConfig
from services.kb.store import MemoryKnowledgeStore
from services.profile.evaluation import read_reports, workflow_observations
from services.profile.models import ReplayRow, RunRow
from services.profile.replays import purge_replays
from shared.drift import compare
from shared.report_files import publish
from shared.schemas.drift import (
    Baseline,
    Cohort,
    Identity,
    Measurement,
    Metric,
    Observations,
)
from tests.conftest import Harness
from tests.test_kb import AUTH, CORPUS, TOKEN

NOW = datetime(2026, 12, 5, tzinfo=UTC)


def measured(value: float | None = 0.8, n: int = 20, dataset: str = "a") -> Observations:
    return Observations(
        measured_at=NOW,
        identity=Identity(
            cohort=Cohort.RETRIEVAL,
            retrieval_config="d" * 64,
            backend="memory",
            dataset=dataset * 64,
            snapshot="b" * 64,
            model="c" * 64,
        ),
        metrics={Metric.RECALL: Measurement(value=value, samples=n)},
    )


@pytest.mark.parametrize(
    ("value", "expected"), [(0.78, "stable"), (0.779, "degraded"), (0.81, "stable")]
)
def test_threshold_is_inclusive_at_tolerance(value: float, expected: str) -> None:
    report = compare(measured(value), Baseline(kind="development", observations=measured()))
    assert report.findings[Metric.RECALL].state == expected


def test_missing_incompatible_and_unmeasured_are_distinct() -> None:
    baseline = Baseline(kind="development", observations=measured())
    assert compare(measured(), None).state == "missing_baseline"
    incompatible = compare(measured(dataset="d"), baseline)
    assert (
        incompatible.state == "incompatible" and incompatible.findings[Metric.RECALL].delta is None
    )
    small = compare(measured(0.0, 1), baseline)
    point = small.findings[Metric.RECALL].current
    assert small.state == "insufficient_samples" and point is not None and point.value == 0
    assert compare(measured(None), baseline).state == "unmeasured"
    assert evaluate_agenticops.drift_exit(incompatible, final=True) == 1


def test_post_ingestion_is_triggered_only_after_success(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = MemoryKnowledgeStore()
    checkpoints: list[int] = []

    def trigger(self: PostIngestionEvaluation) -> str:
        checkpoints.append(store.coverage(30).cards)
        return "queued"

    monkeypatch.setattr(PostIngestionEvaluation, "trigger", trigger)
    settings = KbSettings.model_validate(
        {
            "internal_token": TOKEN,
            "database_url": "unused",
            "evaluation_reports_dir": tmp_path,
        }
    )
    raw = {"records": [record.model_dump(mode="json") for record in CORPUS]}
    with TestClient(create_app(settings, store=store, embedder=HashingEmbedder())) as client:
        assert client.post("/internal/ingest", json=raw).status_code == 401
        response = client.post("/internal/ingest", headers=AUTH, json=raw)
        assert response.status_code == 200 and response.json()["evaluation"] == "queued"
        assert checkpoints == [5]
        assert client.post("/internal/ingest", headers=AUTH, json={}).status_code == 422
        assert checkpoints == [5]


def test_evaluation_timeout_and_concurrent_trigger(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started, release = Event(), Event()
    worker = PostIngestionEvaluation(tmp_path, tmp_path, tmp_path, 2, 30)

    def fail(args: list[str], **kwargs: Any) -> None:
        assert kwargs["timeout"] == 2
        started.set()
        assert release.wait(5)
        raise subprocess.TimeoutExpired(args, 2)

    monkeypatch.setattr(subprocess, "run", fail)
    assert worker.trigger() == "queued"
    assert started.wait(5)
    assert worker.trigger() == "coalesced"
    release.set()
    worker.close()
    worker._executor.shutdown(wait=True)  # noqa: SLF001
    assert worker.trigger() == "unavailable"
    report = json.loads((tmp_path / "ingestion-status.json").read_text())
    assert report["state"] == "evaluation_failed" and report["error"] == "evaluator_timeout"


def test_post_ingestion_measurement_uses_the_ready_loopback_search(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Store(MemoryKnowledgeStore):
        def dispose(self) -> None:
            pass

    store = Store()
    store.set_embedding_meta("embedding@test", 3)
    calls: list[str] = []

    def unexpected(**_kwargs: Any) -> None:
        raise AssertionError("runtime mode must reuse the loaded embedder")

    def route(request: httpx2.Request) -> httpx2.Response:
        assert str(request.url) == "http://127.0.0.1:8000/internal/search"
        assert request.headers["X-Internal-Token"] == TOKEN
        body = json.loads(request.content)
        calls.append(body["mode"])
        return httpx2.Response(
            200,
            json={
                "schema_version": 1,
                "query": body["query"],
                "mode": body["mode"],
                "filters": body["filters"],
                "retrieved_at": NOW.isoformat(),
                "embedding_model": "embedding@test",
                "items": [],
                "sources_in_results": 0,
            },
        )

    client = httpx2.Client
    monkeypatch.setattr(drift_eval, "open_knowledge_base", unexpected)
    monkeypatch.setattr(drift_eval, "evaluation_slot", lambda _url: nullcontext(True))
    monkeypatch.setattr(PgKnowledgeStore, "from_url", lambda _url: store)
    monkeypatch.setattr(
        httpx2, "Client", lambda **kwargs: client(**kwargs, transport=httpx2.MockTransport(route))
    )
    monkeypatch.setenv("IDEAXIS_KB_DATABASE_URL", "postgresql+psycopg://fixture")
    monkeypatch.setenv("IDEAXIS_KB_INTERNAL_TOKEN", TOKEN)
    assert (
        drift_eval.run(
            tmp_path,
            tmp_path / "baselines",
            Path("eval/retrieval/queries.human.yaml"),
            "ingestion",
            measure_only=True,
            runtime_search="http://127.0.0.1:8000",
        )
        == 0
    )
    assert calls == ["hybrid_rerank"] * 20
    reports = read_reports(tmp_path)
    assert reports.retrieval and reports.retrieval.state == "missing_baseline"
    with pytest.raises(ValueError, match="loopback"):
        drift_eval.runtime_search_url("http://example.test:8000")


def test_reports_require_operator_and_fail_closed_with_raw_data(
    harness: Harness,
    tmp_path: Path,
) -> None:
    first = harness.with_profile("operator@example.test")
    other = harness.with_profile("student@example.test")
    run = harness.runs.get(harness.validate(first, "operator idea")["run_id"])
    assert run
    route = "/agenticops/reports"
    assert harness.client.get(route).status_code == 401
    assert harness.client.get(route, headers=first).status_code == 403
    harness.profile.settings.evaluation_operator_ids = frozenset((run.user_id,))
    harness.profile.settings.evaluation_reports_dir = tmp_path
    report = compare(measured(), None)
    publish(tmp_path / "retrieval.json", report)
    (tmp_path / "model.json").write_text('{"prompt":"private model output"}')
    assert harness.client.get(f"{route}?user_id={run.user_id}", headers=other).status_code == 403
    allowed = harness.client.get(route, headers=first)
    assert allowed.status_code == 200 and "private model" not in allowed.text
    assert (
        allowed.json()["retrieval"]["state"] == "missing_baseline"
        and allowed.json()["model"] is None
    )


def test_workflow_rate_and_verdict_counts_use_live_terminal_records(harness: Harness) -> None:
    headers = harness.with_profile()
    good = harness.validate(headers, "working fixture")
    bad = harness.validate(headers, "timeout fixture [mock:scorer_timeout]")
    assert good["status"] == "succeeded" and bad["status"] == "failed"
    with harness.sessions.begin() as session:
        empty = workflow_observations(session, "a" * 64, 7, datetime.now(UTC))
        assert empty.metrics[Metric.FAILURES].value is None
        for run_id in (good["run_id"], bad["run_id"]):
            row = session.get(RunRow, run_id)
            assert row
            row.evidence_mode = "live"
        session.flush()
        measured_workflow = workflow_observations(session, "a" * 64, 7, datetime.now(UTC))
    assert measured_workflow.metrics[Metric.FAILURES].value == 0.5
    assert measured_workflow.metrics[Metric.TIMEOUTS].value == 0.5
    assert measured_workflow.verdicts and measured_workflow.verdicts.go == 1


def test_retention_is_bounded_and_repeatable_on_sqlite(harness: Harness) -> None:
    headers = harness.with_profile()
    run_ids = [harness.validate(headers, f"Private run {i}")["run_id"] for i in range(3)]
    now = datetime.now(UTC)
    with harness.sessions.begin() as session:
        for run_id in run_ids[:2]:
            row = session.get(ReplayRow, run_id)
            assert row and row.payload is not None
            row.expires_at = now - timedelta(seconds=1)
        session.flush()
        assert purge_replays(session, now, limit=1) == 1
    for expected in (1, 0):
        with harness.sessions.begin() as session:
            assert purge_replays(session, now, limit=1) == expected
            active = session.get(ReplayRow, run_ids[2])
            assert active and active.payload is not None


def test_unified_development_never_passes_final_on_synthetic_alone(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(evaluate_agenticops, "command", lambda *_: 0)
    report = tmp_path / "evaluation.json"
    assert evaluate_agenticops.evaluate_all(report, [], [], False, None) == 0
    assert json.loads(report.read_text())["state"] == "unavailable"
    assert evaluate_agenticops.evaluate_all(report, [], [], True, None) == 1
    assert json.loads(report.read_text())["mode"] == "final"

    current = measured()
    reference = Baseline(kind="development", observations=current)
    drift = tmp_path / "current.json"
    publish(drift, compare(current, reference))
    mount = tmp_path / "protected"
    historical = evaluate_agenticops.retrieval_reference(Path("eval/retrieval/baseline.json"))
    assert (
        evaluate_agenticops.evaluate_all(
            report,
            [],
            [drift],
            False,
            None,
            retrieval_baseline=historical,
            publication_dir=mount,
        )
        == 0
    )
    operator = read_reports(mount)
    assert operator.retrieval and operator.retrieval.state == "unmeasured"
    assert operator.evaluation and operator.evaluation.retrieval.state == "unavailable"
    assert operator.evaluation.retrieval_reference == historical


def test_the_historical_reference_rejects_changed_grades_and_retrieval_configuration() -> None:
    path = Path("eval/retrieval/baseline.json")
    base = json.loads(path.read_text())
    queries = load_benchmark(Path("eval/retrieval/queries.human.yaml"))
    snapshot, backend = base["dataset"], base["backend"]
    assert not baseline_mismatches(
        base,
        query_fingerprint=queries_fingerprint(queries),
        judgments=judgment_fingerprint(queries),
        snapshot=snapshot,
        backend=backend,
        config=RetrievalConfig(),
    )
    queries[0].judgments["new-graded-card"] = 1
    assert baseline_mismatches(
        base,
        query_fingerprint=queries_fingerprint(queries),
        judgments=judgment_fingerprint(queries),
        snapshot=snapshot,
        backend=backend,
        config=RetrievalConfig(min_similarity=0.6),
    ) == ["judged pool", "retrieval configuration"]
    reference = development_reference(path)
    observation = reference.observations
    assert observation.metrics[Metric.RECALL].samples == 18
    assert Metric.COVERAGE not in observation.metrics
    changed = observation.model_copy(
        update={"identity": observation.identity.model_copy(update={"retrieval_config": "a" * 64})}
    )
    assert compare(changed, reference).state == "incompatible"


def test_distribution_exposes_only_counts_and_shift() -> None:
    from shared.schemas.drift import Distribution

    identity = Identity(cohort=Cohort.CORPUS, backend="memory", model="c" * 64, freshness_days=30)
    baseline = Observations(
        identity=identity,
        measured_at=NOW,
        sources=Distribution(github=40, devto=60),
        metrics={Metric.SOURCES: Measurement(samples=100)},
    )
    current = baseline.model_copy(update={"sources": Distribution(github=60, devto=40)})
    report = compare(current, Baseline(kind="development", observations=baseline))
    finding = report.findings[Metric.SOURCES]
    assert finding.state == "shifted" and finding.delta == 0.2
    assert finding.current and finding.current.value is None
