"""End-to-end offline Validate flow: HTTP API -> M2 SQL repositories -> M3 -> real M11."""

import json
from collections.abc import Callable
from typing import Any

import pytest

from shared.internal import HEADER
from tests.conftest import INTERNAL_TOKEN, Harness

Make = Callable[..., Harness]


@pytest.mark.parametrize(
    ("scenario", "decision"),
    [
        ("go", "GO"),
        ("pivot", "PIVOT"),
        ("no_go", "NO-GO"),
        ("infeasible", "NO-GO"),
        ("duplicate_product", "GO"),
        ("insufficient", "INSUFFICIENT_EVIDENCE"),
        ("empty_evidence", "INSUFFICIENT_EVIDENCE"),
        ("duplicate_evidence", "GO"),
    ],
)
def test_scenarios_reach_the_m11_decision(harness: Harness, scenario: str, decision: str) -> None:
    headers = harness.with_profile()
    run = harness.validate(headers, f"A study planner for students [mock:{scenario}]")
    assert run["status"] == "succeeded"
    assert run["verdict"]["verdict"] == decision
    assert run["verdict"]["versions"]["engine"] == "m11@v1"
    assert run["evidence_mode"] == "mock"
    assert "not real market research" in run["notice"]


def test_full_journey(harness: Harness) -> None:
    client = harness.client
    headers = harness.with_profile()
    accepted = harness.submit(headers, "Peer tutoring marketplace for first-year students")
    assert accepted["status"] == "queued"
    run = harness.wait(headers, accepted["run_id"])
    assert run["status"] == "succeeded"
    assert run["idea_version"] == 1
    assert run["profile_version"] == 1
    verdict = run["verdict"]
    assert verdict["run_id"] == accepted["run_id"]
    assert verdict["gates"] == {
        "evidence": "pass",
        "feasibility": "pass",
        "risk": "pass",
        "duplicate": "pass",
    }
    assert verdict["score"] == 78.5 and verdict["verdict"] == "GO"
    assert len(verdict["scores"]) == 6

    ideas = client.get("/ideas", headers=headers).json()["items"]
    assert [item["idea"]["id"] for item in ideas] == [accepted["idea_id"]]
    assert ideas[0]["latest_decision"] == "GO"

    versions = client.get(f"/ideas/{accepted['idea_id']}/versions", headers=headers).json()
    assert [v["version"]["version"] for v in versions["versions"]] == [1]
    assert versions["versions"][0]["verdict"]["verdict"] == "GO"
    assert versions["versions"][0]["run_id"] == accepted["run_id"]


def test_profile_must_exist_before_validation(harness: Harness) -> None:
    headers = harness.register()
    response = harness.client.post("/validate", json={"idea_text": "x"}, headers=headers)
    assert response.status_code == 409
    assert response.json() == {"error": {"code": "profile_required"}}


def test_resubmitting_an_idea_creates_versions_and_unchanged_text_reuses_one(
    harness: Harness,
) -> None:
    headers = harness.with_profile()
    first = harness.submit(headers, "Version one [mock:pivot]")
    harness.wait(headers, first["run_id"])
    second = harness.submit(headers, "Version two [mock:go]", idea_id=first["idea_id"])
    assert second["idea_id"] == first["idea_id"] and second["idea_version"] == 2
    harness.wait(headers, second["run_id"])
    again = harness.submit(headers, "Version two [mock:go]", idea_id=first["idea_id"])
    assert again["idea_version"] == 2 and again["run_id"] != second["run_id"]
    harness.wait(headers, again["run_id"])

    versions = harness.client.get(f"/ideas/{first['idea_id']}/versions", headers=headers).json()
    decisions = [v["verdict"]["verdict"] for v in versions["versions"]]
    assert decisions == ["PIVOT", "GO"]
    assert [v["version"]["version"] for v in versions["versions"]] == [1, 2]


def test_idempotency_key_prevents_duplicate_runs(harness: Harness) -> None:
    headers = harness.with_profile()
    first = harness.submit(headers, "Idempotent idea", key="client-key-1")
    second = harness.submit(headers, "Idempotent idea", key="client-key-1")
    assert second["run_id"] == first["run_id"]
    harness.wait(headers, first["run_id"])
    assert len(harness.client.get("/ideas", headers=headers).json()["items"]) == 1
    events = harness.runs.events_after(first["run_id"], 0)
    assert [e.message for e in events].count("Validation started.") == 1
    assert sum(e.kind.value == "result" for e in events) == 1


def test_progress_events_stream_in_order_and_include_the_result(harness: Harness) -> None:
    headers = harness.with_profile()
    accepted = harness.submit(headers, "Streamed idea")
    with harness.client.stream(
        "GET", f"/runs/{accepted['run_id']}/events", headers=headers
    ) as response:
        assert response.headers["content-type"].startswith("text/event-stream")
        body = "".join(response.iter_text())
    frames = [f for f in body.split("\n\n") if f.startswith("id:")]
    events = [json.loads(f.split("data: ", 1)[1]) for f in frames]
    assert [e["sequence"] for e in events] == list(range(1, len(events) + 1))
    assert events[0]["status"] == "queued"
    assert events[-1]["kind"] == "result" and events[-1]["status"] == "succeeded"
    agents = {e["agent"] for e in events if e["agent"]}
    assert agents == {"demand_pain", "competition_differentiation", "feasibility", "risk"}
    assert "mock" in events[0]["message"].lower()
    # Resuming after the third event replays only what follows.
    with harness.client.stream(
        "GET", f"/runs/{accepted['run_id']}/events?after=3", headers=headers
    ) as response:
        resumed = "".join(response.iter_text())
    assert resumed.count("\nevent: progress") + resumed.startswith("event") == len(events) - 3


def test_traces_use_one_run_id_and_exclude_idea_text_and_secrets(harness: Harness) -> None:
    headers = harness.with_profile()
    text = "Confidential pitch about proprietary widgets"
    accepted = harness.submit(headers, text)
    harness.wait(headers, accepted["run_id"])
    runs = harness.runs
    traces = runs.traces(accepted["run_id"])
    assert traces and {t.run_id for t in traces} == {accepted["run_id"]}
    assert [t.step_id for t in traces] == list(range(1, len(traces) + 1))
    root, *children = traces
    assert root.operation == "validate_started" and root.parent_step is None
    assert root.config_version and root.config_version.startswith("validate@v1-")
    assert {t.trace_id for t in traces} == {accepted["run_id"]}
    by_id = {t.step_id: t for t in traces}
    assert all(t.parent_step and t.parent_step in by_id for t in children)
    assert all(t.parent_step == root.step_id for t in children if t.attempt is None)
    assert all(t.parent_step < t.step_id for t in children if t.parent_step is not None)
    for trace in traces:
        assert trace.started_at is not None and trace.finished_at is not None
        assert trace.started_at <= trace.finished_at == trace.ts
        assert trace.outcome == "succeeded"
        assert trace.input is None
    verdict_step = next(t for t in traces if t.module == "m11")
    assert verdict_step.evidence_ids and verdict_step.engine_version and verdict_step.config_version
    assert verdict_step.calls == 1 and verdict_step.steps == 1
    dumped = json.dumps([t.model_dump(mode="json") for t in traces])
    events = json.dumps(
        [e.model_dump(mode="json") for e in runs.events_after(accepted["run_id"], 0)]
    )
    for blob in (dumped, events):
        assert "Confidential" not in blob and "Bearer" not in blob
        assert headers["Authorization"].split()[1] not in blob


def test_second_run_for_unchanged_inputs_hits_the_cache(harness: Harness) -> None:
    headers = harness.with_profile()
    first = harness.submit(headers, "Cacheable idea")
    harness.wait(headers, first["run_id"])
    assert harness.cache.stats.hits == 0
    second = harness.submit(headers, "Cacheable idea", idea_id=first["idea_id"])
    run = harness.wait(headers, second["run_id"])
    assert harness.cache.stats.hits == 1
    assert run["verdict"]["verdict"] == "GO"
    runs = harness.runs
    hit = next(t for t in runs.traces(second["run_id"]) if t.operation == "scoring_cache_lookup")
    assert hit.cache_hit and hit.cache_status == "hit" and hit.evidence_ids
    miss = next(t for t in runs.traces(first["run_id"]) if t.operation == "scoring_cache_lookup")
    assert not miss.cache_hit and miss.cache_status == "miss"
    assert not any(t.operation == "score_dimensions" for t in runs.traces(second["run_id"]))
    messages = [e.message for e in runs.events_after(second["run_id"], 0)]
    assert any("Cache hit" in (m or "") for m in messages)


def test_profile_change_invalidates_the_cache(harness: Harness) -> None:
    headers = harness.with_profile()
    first = harness.submit(headers, "Profile sensitive idea")
    harness.wait(headers, first["run_id"])
    changed = {**{"skills": ["Python"]}, "hours_per_week": 20}
    update = {
        "skills": ["Python"], "hours_per_week": 20, "weeks_available": 12, "team_size": 2,
        "compute": "laptop", "goal": "portfolio", "interests": ["education"],
    }  # fmt: skip
    assert (
        changed and harness.client.put("/profile", json=update, headers=headers).status_code == 200
    )
    second = harness.submit(headers, "Profile sensitive idea", idea_id=first["idea_id"])
    run = harness.wait(headers, second["run_id"])
    assert run["profile_version"] == 2
    assert harness.cache.stats.hits == 0


def test_cache_is_not_shared_between_users(harness: Harness) -> None:
    alice = harness.with_profile("alice@example.com")
    bob = harness.with_profile("bob@example.com")
    harness.validate(alice, "Same words")
    harness.validate(bob, "Same words")
    assert harness.cache.stats.hits == 0


def test_concurrent_runs_all_complete_without_duplicates(harness: Harness) -> None:
    headers = harness.with_profile()
    accepted = [harness.submit(headers, f"Concurrent idea {n}") for n in range(6)]
    runs: list[dict[str, Any]] = [harness.wait(headers, a["run_id"]) for a in accepted]
    assert {r["status"] for r in runs} == {"succeeded"}
    assert len({r["run_id"] for r in runs}) == 6
    for run in runs:
        events = harness.runs.events_after(run["run_id"], 0)
        assert sum(e.kind.value == "result" for e in events) == 1


def test_runs_with_the_real_m11_use_the_profile_snapshot(harness: Harness) -> None:
    headers = harness.with_profile()
    accepted = harness.submit(headers, "Snapshot idea [mock:infeasible]")
    run = harness.wait(headers, accepted["run_id"])
    assert run["verdict"]["gates"]["feasibility"] == "fail"
    assert "Hours gap" in run["verdict"]["reason"]


def test_trace_endpoint_preserves_legacy_ack_and_rejects_unrelated_parents(
    harness: Harness,
) -> None:
    headers = harness.with_profile()
    first = harness.validate(headers, "First trace boundary")
    second = harness.validate(headers, "Second trace boundary")
    first_steps = harness.runs.traces(first["run_id"])
    root = first_steps[0]
    path = f"/internal/runs/{first['run_id']}/traces"
    internal = {HEADER: INTERNAL_TOKEN}

    child = root.model_dump(mode="json") | {
        "parent_step": root.step_id,
        "operation": "test_step",
    }
    assert harness.profile_client.post(path, json=child).status_code == 401
    old_response = harness.profile_client.post(path, json=child, headers=internal)
    assert old_response.json() == {"schema_version": 1, "ok": True}
    invalid = [
        child | {"input": "private input"},
        child | {"error": "provider leaked a secret"},
        child | {"parent_step": 9999, "cost_usd": 20},
        child | {"trace_id": second["run_id"], "cost_usd": 20},
    ]
    for body in invalid:
        assert harness.profile_client.post(path, json=body, headers=internal).status_code == 422
    stored = harness.runs.get(first["run_id"])
    assert stored is not None and stored.cost_usd == 0

    opted_in = harness.profile_client.post(
        path, json=child, headers=internal, params={"return_step": True}
    )
    assert opted_in.json() == {
        "schema_version": 1,
        "ok": True,
        "step_id": len(first_steps) + 2,
    }
