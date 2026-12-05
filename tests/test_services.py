"""Service boundaries, internal authentication, recovery and the review-driven security fixes."""

import ast
import asyncio
import json
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx2
import pytest
from pydantic import SecretStr
from sqlalchemy import text

from services.gateway.profile_client import OrchestratorClient
from services.orchestrator.fixtures import AGENT_DIMENSIONS, fixture_agents
from services.orchestrator.ports import StepBudget
from services.orchestrator.settings import OrchestratorSettings
from services.profile.settings import ProfileSettings
from shared.cache_keys import scoring_cache_key
from shared.errors import NotFound, UpstreamUnavailable
from shared.http import ApiError
from shared.internal import HEADER
from shared.internal_client import InternalClient
from shared.schemas.runs import RunState
from shared.schemas.verdict import Dimension
from tests.conftest import INTERNAL_TOKEN, PASSWORD, Harness

Make = Callable[..., Harness]
ROOT = Path(__file__).resolve().parents[1]


def imports_of(package: str) -> set[str]:
    found: set[str] = set()
    for path in (ROOT / "services" / package).rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                found.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                found.add(node.module)
    return found


def test_service_packages_do_not_reach_into_each_other() -> None:
    gateway, orchestrator, profile = (imports_of(p) for p in ("gateway", "orchestrator", "profile"))
    assert not any(m.startswith(("sqlalchemy", "alembic", "redis", "psycopg")) for m in gateway)
    assert not any(m.startswith(("services.profile", "services.orchestrator")) for m in gateway)
    assert not any(m.startswith(("services.profile", "services.gateway")) for m in orchestrator)
    assert not any(m.startswith(("sqlalchemy", "redis", "psycopg")) for m in orchestrator)
    assert not any(m.startswith(("services.orchestrator", "services.gateway")) for m in profile)


@pytest.mark.parametrize(
    ("app", "path"),
    [
        ("profile", "/internal/users/u_1/profile"),
        ("profile", "/internal/runs/run_1"),
        ("profile", "/internal/cache/ideaxis:v1:scoring:" + "a" * 64),
        ("orchestrator", "/internal/runs/run_1/execute"),
    ],
)
def test_internal_routes_reject_missing_and_wrong_tokens(
    harness: Harness, app: str, path: str
) -> None:
    client = harness.profile_client if app == "profile" else harness.orch_client
    method = "POST" if app == "orchestrator" else "GET"
    for headers in ({}, {HEADER: "wrong"}, {HEADER: INTERNAL_TOKEN[:-1]}):
        response = client.request(method, path, headers=headers)
        assert response.status_code == 401
        assert response.json() == {"error": {"code": "unauthenticated"}}


def test_gateway_does_not_expose_internal_routes(harness: Harness) -> None:
    for path in ("/internal/runs/run_1", "/internal/auth/login", "/internal/ratelimit"):
        assert harness.client.request("GET", path).status_code in {404, 405}
        assert harness.client.post(path, headers={HEADER: INTERNAL_TOKEN}).status_code in {404, 405}


def test_service_probes_and_readiness_cascade(harness: Harness) -> None:
    assert harness.profile_client.get("/ready").json() == {"status": "ready", "service": "profile"}
    assert harness.orch_client.get("/ready").json() == {
        "status": "ready",
        "service": "orchestrator",
    }
    assert harness.client.get("/ready").status_code == 200

    class Down:
        def ready(self) -> bool:
            return False

    harness.orch.store = Down()  # type: ignore[assignment]
    assert harness.orch_client.get("/ready").status_code == 503
    assert harness.orch_client.get("/health").status_code == 200
    assert harness.client.get("/ready").status_code == 503  # M1 depends on M3
    assert harness.client.get("/health").status_code == 200


def test_settings_reject_weak_secrets() -> None:
    with pytest.raises(ValueError):
        ProfileSettings(
            database_url=SecretStr("sqlite://"),
            auth_secret=SecretStr("short"),
            internal_token=SecretStr(INTERNAL_TOKEN),
        )
    with pytest.raises(ValueError):
        OrchestratorSettings(internal_token=SecretStr("short"))
    with pytest.raises(ValueError):
        OrchestratorSettings(internal_token=SecretStr(INTERNAL_TOKEN), evidence_provider="live")  # type: ignore[arg-type]


def test_internal_client_maps_errors() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        path = request.url.path
        if path == "/missing":
            return httpx2.Response(404, json={"error": {"code": "not_found"}})
        if path == "/limited":
            return httpx2.Response(429, json={"error": {"code": "rate_limited"}})
        if path == "/broken":
            return httpx2.Response(500, text="boom")
        if path == "/down":
            raise httpx2.ConnectError("refused")
        return httpx2.Response(200, json={"ok": True})

    client = InternalClient(
        httpx2.Client(transport=httpx2.MockTransport(handler), base_url="http://m2"), "t"
    )
    assert client.call("GET", "/fine") == {"ok": True}
    with pytest.raises(NotFound):
        client.call("GET", "/missing")
    with pytest.raises(ApiError):
        client.call("GET", "/limited")
    for path in ("/broken", "/down"):
        with pytest.raises(UpstreamUnavailable):
            client.call("GET", path)


# --- mock gating ------------------------------------------------------------------------------


def test_scenario_markers_are_ignored_unless_explicitly_enabled(make_harness: Make) -> None:
    harness = make_harness(mock_markers_enabled=False)
    headers = harness.with_profile()
    run = harness.validate(headers, "Anything at all [mock:no_go]")
    assert run["verdict"]["verdict"] == "GO"  # default scenario, marker ignored
    assert run["evidence_mode"] == "mock" and "not real market research" in run["notice"]


def test_default_scenario_is_configurable_and_part_of_the_cache_identity(
    make_harness: Make,
) -> None:
    harness = make_harness(mock_markers_enabled=False, mock_default_scenario="pivot")
    headers = harness.with_profile()
    assert harness.validate(headers, "Pivot by configuration")["verdict"]["verdict"] == "PIVOT"
    name = harness.orch.workflow._evidence.name  # noqa: SLF001
    assert name.endswith(":pivot:markers-off")


def test_live_run_is_refused_by_the_mock_provider(make_harness: Make) -> None:
    harness = make_harness(evidence_mode="live")
    headers = harness.with_profile()
    run = harness.validate(headers, "Mode mismatch")
    assert run["status"] == "failed" and run["error"] == "evidence_mode_mismatch"
    assert run["evidence_mode"] == "live" and "mock scorers" in run["notice"]


# --- agent layout -----------------------------------------------------------------------------


def test_four_scorers_cover_six_dimensions_with_risk_isolated() -> None:
    assert list(AGENT_DIMENSIONS) == [
        "demand_pain",
        "competition_differentiation",
        "feasibility",
        "risk",
    ]
    assert AGENT_DIMENSIONS["risk"] == (Dimension.RISK,)
    assert Dimension.LEARNING in AGENT_DIMENSIONS["feasibility"]
    covered = [d for dims in AGENT_DIMENSIONS.values() for d in dims]
    assert sorted(covered) == sorted(Dimension) and len(covered) == 6
    assert [a.name for a in fixture_agents()] == list(AGENT_DIMENSIONS)


def test_run_reports_each_agent_and_all_six_scores(harness: Harness) -> None:
    headers = harness.with_profile()
    run = harness.validate(headers, "Layout check")
    assert {s["dimension"] for s in run["verdict"]["scores"]} == {d.value for d in Dimension}
    agents = {e.agent for e in harness.runs.events_after(run["run_id"], 0) if e.agent}
    assert agents == set(AGENT_DIMENSIONS)


# --- security fixes ---------------------------------------------------------------------------


def test_reusing_an_idempotency_key_with_a_different_body_is_a_conflict(harness: Harness) -> None:
    headers = harness.with_profile()
    first = harness.submit(headers, "Original text", key="key-1")
    harness.wait(headers, first["run_id"])
    again = harness.client.post(
        "/validate",
        json={"idea_text": "Different text"},
        headers={**headers, "Idempotency-Key": "key-1"},
    )
    assert again.status_code == 409 and again.json() == {"error": {"code": "idempotency_conflict"}}
    same = harness.submit(headers, "Original text", key="key-1")
    assert same["run_id"] == first["run_id"]


def test_login_is_limited_per_account_as_well_as_per_address(make_harness: Make) -> None:
    harness = make_harness(login_rate_limit_per_minute=3)  # registration logs in once
    harness.register("victim@example.com")
    body = {"email": "victim@example.com", "password": "wrong password!"}
    codes = [harness.client.post("/auth/login", json=body).status_code for _ in range(4)]
    assert codes == [401, 401, 429, 429]
    other = {"email": "other@example.com", "password": "wrong password!"}
    assert harness.client.post("/auth/login", json=other).status_code == 401


def test_event_streams_are_rate_limited_per_user(make_harness: Make) -> None:
    harness = make_harness(events_rate_limit_per_minute=2)
    headers = harness.with_profile()
    run_id = harness.submit(headers, "Streamed")["run_id"]
    harness.wait(headers, run_id)
    codes = []
    for _ in range(3):
        with harness.client.stream("GET", f"/runs/{run_id}/events", headers=headers) as response:
            codes.append(response.status_code)
    assert codes == [200, 200, 429]


def test_cache_api_rejects_malformed_keys_and_oversized_values(harness: Harness) -> None:
    headers = {HEADER: INTERNAL_TOKEN}
    body = {"value": "x", "ttl_seconds": 10}
    assert (
        harness.profile_client.put(
            "/internal/cache/anything", json=body, headers=headers
        ).status_code
        == 422
    )
    key = scoring_cache_key(
        user_id="u",
        idea_id="i",
        idea_version=1,
        profile_version=1,
        rubrics_version="r",
        evidence_provider="p",
    )
    assert (
        harness.profile_client.put(f"/internal/cache/{key}", json=body, headers=headers).status_code
        == 200
    )
    huge = {"value": "x" * 300000, "ttl_seconds": 10}
    assert (
        harness.profile_client.put(f"/internal/cache/{key}", json=huge, headers=headers).status_code
        == 422
    )


def test_a_corrupted_cache_entry_is_ignored_and_replaced(harness: Harness) -> None:
    headers = harness.with_profile()
    first = harness.submit(headers, "Cache poisoning check")
    harness.wait(headers, first["run_id"])
    run = harness.runs.get(first["run_id"])
    assert run is not None and run.idea_id is not None and run.idea_version is not None
    key = scoring_cache_key(
        user_id=run.user_id,
        idea_id=run.idea_id,
        idea_version=run.idea_version,
        profile_version=run.profile_version,
        rubrics_version="rubrics@v1",
        evidence_provider=harness.orch.workflow._evidence.name,  # noqa: SLF001
    )
    stored = harness.cache.get(key)
    assert stored is not None and json.loads(stored)["evidence_mode"] == "mock"
    harness.cache.set(key, '{"evidence_mode": "live", "scores": "garbage"}', 60)
    second = harness.submit(headers, "Cache poisoning check", idea_id=first["idea_id"])
    assert harness.wait(headers, second["run_id"])["status"] == "succeeded"
    replaced = harness.cache.get(key)
    assert replaced is not None and json.loads(replaced)["evidence_mode"] == "mock"


def test_logs_from_all_services_exclude_secrets_and_idea_text(
    make_harness: Make, capsys: pytest.CaptureFixture[str]
) -> None:
    harness = make_harness()
    headers = harness.with_profile()
    harness.validate(headers, "Highly confidential widget pitch")
    harness.client.post(
        "/auth/login", json={"email": "student@example.com", "password": "wrong password!"}
    )
    captured = capsys.readouterr()
    logs = captured.err + captured.out
    token = headers["Authorization"].split()[1]
    for secret in (
        PASSWORD,
        "wrong password!",
        token,
        INTERNAL_TOKEN,
        "Highly confidential",
        "student@example.com",
    ):
        assert secret not in logs
    events = [json.loads(line) for line in logs.splitlines() if line.startswith("{")]
    assert {e["service"] for e in events if "service" in e} >= {
        "gateway",
        "profile",
        "orchestrator",
    }


def test_budget_counters_are_released_after_a_run(harness: Harness) -> None:
    headers = harness.with_profile()
    harness.validate(headers, "Budget release")
    budget = harness.orch.workflow._budget  # noqa: SLF001
    assert isinstance(budget, StepBudget) and not budget._steps  # noqa: SLF001


# --- failure recovery -------------------------------------------------------------------------


def age(harness: Harness, run_id: str, seconds: int = 3600) -> None:
    old = datetime.now(UTC) - timedelta(seconds=seconds)
    with harness.engine.begin() as connection:
        connection.execute(
            text("UPDATE runs SET updated_at = :ts WHERE id = :id"),
            {"ts": old.replace(tzinfo=None).isoformat(sep=" "), "id": run_id},
        )


def queued_run(harness: Harness) -> tuple[dict[str, str], str]:
    headers = harness.with_profile()
    user_id = harness.profile.accounts.authenticate(headers["Authorization"].split()[1])
    from shared.schemas.api import ValidateRequest

    submission = harness.profile.validation.submit(
        user_id, ValidateRequest(idea_text="Orphaned"), None
    )
    return headers, submission.run.id


def test_gateway_survives_a_failed_orchestrator_handoff_and_recovery_finishes_the_run(
    harness: Harness,
) -> None:
    down = httpx2.Client(
        transport=httpx2.MockTransport(lambda request: httpx2.Response(503)), base_url="http://m3"
    )
    harness.gateway.orchestrator = OrchestratorClient(InternalClient(down, INTERNAL_TOKEN))
    headers = harness.with_profile()
    accepted = harness.submit(headers, "Handoff lost")
    assert accepted["status"] == "queued"
    time.sleep(0.2)
    assert (
        harness.client.get(f"/runs/{accepted['run_id']}", headers=headers).json()["status"]
        == "queued"
    )
    age(harness, accepted["run_id"], 120)
    queued, failed = asyncio.run(harness.orch.recover_once())
    assert (queued, failed) == (1, 0)
    assert harness.wait(headers, accepted["run_id"])["status"] == "succeeded"


def test_recovery_closes_abandoned_running_runs_and_leaves_fresh_ones(harness: Harness) -> None:
    headers, run_id = queued_run(harness)
    assert harness.runs.transition(run_id, RunState.RUNNING, "claimed by a crashed worker")
    assert asyncio.run(harness.orch.recover_once()) == (0, 0)  # fresh: untouched
    age(harness, run_id)
    assert asyncio.run(harness.orch.recover_once()) == (0, 1)
    run = harness.wait(headers, run_id)
    assert run["status"] == "failed" and run["error"] == "interrupted"
    assert asyncio.run(harness.orch.recover_once()) == (0, 0)  # terminal states are never revisited


def test_recovery_never_touches_paused_or_finished_runs(harness: Harness) -> None:
    headers, run_id = queued_run(harness)
    harness.runs.transition(run_id, RunState.RUNNING, "go")
    harness.runs.transition(run_id, RunState.WAITING_FOR_ANSWER, "asked")
    age(harness, run_id)
    assert asyncio.run(harness.orch.recover_once()) == (0, 0)
    record = harness.runs.get(run_id)
    assert record is not None and record.status == RunState.WAITING_FOR_ANSWER
    assert headers  # the owner can still read the paused run
    assert (
        harness.client.get(f"/runs/{run_id}", headers=headers).json()["status"]
        == "waiting_for_answer"
    )


def test_stale_listing_ignores_terminal_states(harness: Harness) -> None:
    response = harness.profile_client.get(
        "/internal/runs/stale",
        params={"states": ["succeeded", "failed"], "older_than_seconds": 1},
        headers={HEADER: INTERNAL_TOKEN},
    )
    assert response.status_code == 200 and response.json()["runs"] == []


def test_m2_refuses_terminal_transitions_and_foreign_verdicts(harness: Harness) -> None:
    headers, run_id = queued_run(harness)
    auth = {HEADER: INTERNAL_TOKEN}
    client = harness.profile_client
    for target in ("succeeded", "failed", "cancelled", "queued"):
        body = {"target": target, "message": "x"}
        assert (
            client.post(f"/internal/runs/{run_id}/transition", json=body, headers=auth).status_code
            == 422
        )
    done = harness.validate(headers, "Source of a real verdict")
    forged = {"verdict": done["verdict"], "message": "attach to another run"}
    forged_response = client.post(f"/internal/runs/{run_id}/succeed", json=forged, headers=auth)
    assert forged_response.status_code == 422
    record = harness.runs.get(run_id)
    assert record is not None and record.status == RunState.QUEUED
    assert harness.runs.verdict(run_id) is None
