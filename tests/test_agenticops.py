"""Owner-scoped telemetry through M1 and atomic preflight reservations."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest

from services.orchestrator.ports import BudgetExceeded, StepBudget
from services.profile.agenticops import aggregate
from shared.schemas.agenticops import RunSummary
from shared.schemas.runs import RunState, TraceKind, TraceRecord, Workflow
from tests.conftest import Harness


def test_operational_coverage_counts_only_recorded_events() -> None:
    now = datetime.now(UTC)
    run = RunSummary(
        run_id="observed",
        idea_id=None,
        idea_version=None,
        workflow=Workflow.VALIDATE,
        status=RunState.SUCCEEDED,
        created_at=now,
        updated_at=now,
        elapsed_ms=100,
    )
    other = run.model_copy(update={"run_id": "unmeasured"})
    scoring = TraceRecord.model_validate(
        {
            "run_id": "observed",
            "trace_id": "observed",
            "step_id": 1,
            "agent": "demand_pain",
            "kind": "llm_call",
            "module": "m9",
            "operation": "score_dimensions",
            "outcome": "succeeded",
            "started_at": now,
            "finished_at": now,
            "ts": now,
            "latency_ms": 32,
            "cost_usd": 0,
            "model_calls": 1,
            "fallback_count": 0,
        }
    )
    decisions = [
        scoring.model_copy(update={"operation": operation, "kind": TraceKind.DECISION})
        for operation in ("approval_approved", "discovery_declined")
    ]
    check = scoring.model_copy(
        update={"operation": "scorer_injection_filter", "blocked_injections": 2}
    )
    metrics = aggregate([run, other], [scoring, *decisions, check])
    assert metrics.agent_latency_ms["demand_pain"].total == 32
    assert metrics.blocked_injections.total == 2
    assert metrics.approval_decisions == {"approved": 1, "declined": 1}
    assert metrics.cost_per_verdict_usd == 0
    assert metrics.costed_verdicts == 1 and metrics.completed_validate == 2
    assert aggregate([other], []).blocked_injections.total is None


def test_read_paths_require_auth_and_filter_by_owner(harness: Harness) -> None:
    alice = harness.with_profile("alice@example.test")
    bob = harness.with_profile("bob@example.test")
    first = harness.validate(alice, "One private idea")
    second = harness.validate(alice, "Second private idea")
    foreign = harness.validate(bob, "Other private idea")
    path = f"/runs/{first['run_id']}"
    for route in ("/runs", "/metrics", f"{path}/trace", f"{path}/metrics"):
        assert harness.client.get(route).status_code == 401
    for suffix in ("trace", "metrics"):
        assert harness.client.get(f"{path}/{suffix}", headers=bob).status_code == 404
        assert harness.client.get(f"/runs/run_missing/{suffix}", headers=alice).status_code == 404
    page = harness.client.get("/runs?limit=1", headers=alice).json()
    assert page["items"][0]["run_id"] == second["run_id"] and page["next_offset"] == 1
    last = harness.client.get("/runs?limit=1&offset=1", headers=alice).json()
    assert last["items"][0]["run_id"] == first["run_id"] and last["next_offset"] is None
    assert (
        harness.client.get("/runs", headers=bob).json()["items"][0]["run_id"] == foreign["run_id"]
    )
    assert harness.client.get("/metrics", headers=alice).json()["runs"] == {"succeeded": 2}
    assert harness.client.get("/metrics?scope=all&user_id=alice", headers=bob).json()["runs"] == {
        "succeeded": 1
    }
    assert harness.client.get("/metrics?limit=51", headers=alice).status_code == 422
    assert harness.profile_client.get(f"/internal/users/internal{path}/trace").status_code == 401


def test_trace_cursor_and_legacy_redaction_preserve_known_and_missing_usage(
    harness: Harness,
) -> None:
    headers = harness.with_profile()
    run = harness.validate(headers, "Do not expose this idea")
    run_id = run["run_id"]
    root_url = f"/runs/{run_id}"
    stored = harness.runs.append_trace(
        TraceRecord(
            run_id=run_id,
            step_id=1,
            kind=TraceKind.LLM_CALL,
            ts=datetime.now(UTC),
            agent="private-legacy-agent",
            latency_ms=17,
            model="raw-model-secret",
            input="raw-secret-prompt",
            output="raw-secret-result",
            error="raw-secret-error",
            cost_usd=0.2,
            tokens_in=11,
            tokens_out=0,
        )
    )
    assert stored is not None
    first = harness.client.get(f"{root_url}/trace?limit=1", headers=headers).json()
    assert first["items"][0]["step_id"] == first["next_after"] == 1
    more = harness.client.get(f"{root_url}/trace?after=1", headers=headers)
    assert more.status_code == 200 and "raw-secret" not in more.text
    item = more.json()["items"][-1]
    assert item["step_id"] == stored.step_id and item["agent"] is None
    assert item["latency_ms"] == 17 and item["model_calls"] is None
    assert item["tokens_in"] == 11 and item["cost_usd"] == 0.2
    assert not {"input", "output", "error"} & set(item)

    report = harness.client.get(f"{root_url}/metrics", headers=headers).json()
    metrics = report["metrics"]
    assert report["run"]["elapsed_ms"] >= 0
    assert metrics["operations"]["unknown"] == 1
    assert metrics["attempts"]["succeeded"] == 6
    assert metrics["usage"]["calls"]["total"] == 6
    assert metrics["usage"]["model_calls"]["total"] is None
    assert metrics["usage"]["tokens_in"] == {
        "total": 11,
        "measured": 1,
        "unmeasured": 4,
        "partial": 0,
    }
    assert metrics["usage"]["cost_usd"]["total"] == 0.2
    assert metrics["cache_misses"] == 1 and metrics["cache_hit_rate"] == 0.0


def test_empty_metrics_preserve_unknown(harness: Harness) -> None:
    headers = harness.with_profile()
    empty = harness.client.get("/metrics", headers=headers).json()
    assert empty["runs"] == {}
    assert empty["cache_hit_rate"] is None and empty["cache_hits"] == 0
    assert empty["usage"]["pages"] == {"total": None, "measured": 0, "unmeasured": 0, "partial": 0}


def test_call_budget_prevents_next_adapter_work(harness: Harness) -> None:
    harness.orch.workflow._budget = StepBudget(max_calls=1)  # noqa: SLF001
    headers = harness.with_profile()
    run = harness.validate(headers, "Use the final adapter call for evidence")
    assert run["status"] == "failed" and run["error"] == "budget_exceeded"
    metrics = harness.client.get(f"/runs/{run['run_id']}/metrics", headers=headers).json()[
        "metrics"
    ]
    assert metrics["attempts"]["succeeded"] == 1
    assert metrics["usage"]["calls"]["total"] == 1


def test_parallel_reservations_are_atomic_and_failed_reservation_spends_nothing() -> None:
    budget = StepBudget(max_steps=1, max_calls=2, max_pages=1, max_tokens=500, max_cost_usd=0.3)

    def reserve(_: int) -> bool:
        try:
            budget.charge("run", "model", steps=0, calls=1, pages=1, tokens=500, cost_usd=0.3)
        except BudgetExceeded:
            return False
        return True

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sum(pool.map(reserve, range(12))) == 1
    budget.charge("run", "last_call", steps=1, calls=1)
    with pytest.raises(BudgetExceeded):
        budget.charge("run", "over_budget", steps=0, calls=1)
    budget.release("run")
    assert reserve(0)


def test_attempt_metrics_count_retries_without_double_counting(harness: Harness) -> None:
    headers = harness.with_profile()
    run = harness.validate(headers, "Invalid model response [mock:invalid_scorer]")
    assert run["status"] == "failed"
    path = f"/runs/{run['run_id']}"
    traces = harness.client.get(f"{path}/trace", headers=headers).json()["items"]
    failed = [row for row in traces if row["attempt"] and row["outcome"] == "failed"]
    assert len(failed) >= 2 and {row["attempt"] for row in failed} == {1, 2}
    assert all(
        row["parent_step"] and row["error_category"] == "dependency_failed" for row in failed
    )
    metrics = harness.client.get(f"{path}/metrics", headers=headers).json()["metrics"]
    assert metrics["attempts"]["failed"] == len(failed)
    assert metrics["usage"]["calls"]["total"] == sum(
        row["calls"] or 0 for row in traces if row["attempt"] is None
    )
