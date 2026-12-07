import json
import time
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx2
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from services.gateway.container import Container as GatewayContainer
from services.gateway.container import build_container
from services.gateway.main import create_app as gateway_app
from services.gateway.settings import GatewaySettings
from services.orchestrator.container import OrchestratorContainer, build_orchestrator_container
from services.orchestrator.http_store import HttpRunStore, HttpScoringCache
from services.orchestrator.main import create_app as orchestrator_app
from services.orchestrator.ports import (
    EvidenceProvider,
    ScorerIdentity,
    ValidationAgent,
    VerdictClient,
)
from services.orchestrator.settings import OrchestratorSettings
from services.orchestrator.verdict_client import HttpVerdictClient
from services.profile.cache import Cache
from services.profile.container import ProfileContainer, build_profile_container
from services.profile.db import Base, create_db_engine
from services.profile.main import create_app as profile_app
from services.profile.repositories import SqlIdeaRepository, SqlRunRepository
from services.profile.settings import ProfileSettings
from services.verdict.main import create_app as verdict_app
from services.verdict.rules import VerdictSettings
from shared.internal import HEADER
from shared.internal_client import InternalClient
from shared.schemas.approvals import PauseApproval, RunClaim, StartRun, UnitsBudget
from shared.schemas.critic import EvaluationContext
from shared.schemas.internal import RunRecord
from shared.schemas.replay import ReplayInputs
from shared.schemas.runs import ProgressKind, RunState, TraceRecord
from shared.schemas.verdict import Verdict, VerdictRequest

WORKED_EXAMPLE = Path(__file__).parent / "fixtures" / "portfolio-verdict.json"
AUTH_SECRET = "test-secret-" + "x" * 32
INTERNAL_TOKEN = "internal-token-" + "i" * 32
PASSWORD = "correct horse battery"

PROFILE: dict[str, Any] = {
    "skills": ["Python", "React"],
    "hours_per_week": 10,
    "weeks_available": 12,
    "team_size": 2,
    "compute": "laptop",
    "goal": "portfolio",
    "interests": ["education"],
}


@pytest.fixture
def example_payload() -> dict[str, object]:
    payload: dict[str, object] = json.loads(WORKED_EXAMPLE.read_text(encoding="utf-8"))
    return payload


@pytest.fixture
def request_data(example_payload: dict[str, object]) -> VerdictRequest:
    return VerdictRequest.model_validate(example_payload)


@pytest.fixture
def rules() -> VerdictSettings:
    return VerdictSettings()


def real_verdict_client() -> HttpVerdictClient:
    """Call the real M11 FastAPI application through an in-process ASGI transport."""
    transport = httpx2.ASGITransport(app=verdict_app())
    return HttpVerdictClient(httpx2.AsyncClient(transport=transport, base_url="http://verdict"))


class LocalRunStore:
    """RunStore over the SQL repositories, for workflow tests without the M2 HTTP layer."""

    def __init__(self, runs: SqlRunRepository, ideas: SqlIdeaRepository) -> None:
        self._runs = runs
        self._ideas = ideas

    def claim_run(self, run_id: str, body: StartRun) -> RunClaim:
        return self._runs.claim_run(run_id, body)

    def reserve_budget(self, run_id: str, units: UnitsBudget) -> bool:
        return self._runs.reserve_budget(run_id, units)

    def request_approval(self, run_id: str, body: PauseApproval) -> bool:
        return self._runs.request_approval(run_id, body)

    def recover_approvals(self) -> list[str]:
        return self._runs.recover_approvals()

    def get(self, run_id: str) -> RunRecord | None:
        return self._runs.get(run_id)

    def idea_text(self, run_id: str) -> str | None:
        run = self._runs.get(run_id)
        if run is None or run.idea_id is None or run.idea_version is None:
            return None
        return self._ideas.version_text(run.idea_id, run.idea_version)

    def request_clarification(self, run_id: str, question: str) -> bool:
        return self._runs.request_clarification(run_id, question)

    def transition(self, run_id: str, target: RunState, message: str) -> bool:
        return self._runs.transition(run_id, target, message)

    def finish_succeeded(
        self,
        run_id: str,
        verdict: Verdict,
        message: str,
        replay: ReplayInputs | None = None,
        *,
        evaluation: EvaluationContext | None = None,
    ) -> bool:
        return self._runs.finish_succeeded(run_id, verdict, message, replay, evaluation=evaluation)

    def finish_failed(self, run_id: str, error: str, message: str) -> bool:
        return self._runs.finish_failed(run_id, error, message)

    def append_event(
        self,
        run_id: str,
        kind: ProgressKind,
        message: str,
        *,
        agent: str | None = None,
        tool: str | None = None,
    ) -> object:
        return self._runs.append_event(run_id, kind, message, agent=agent, tool=tool)

    def append_trace(self, record: TraceRecord) -> int | None:
        stored = self._runs.append_trace(record)
        return stored.step_id if stored else None

    def stale(self, states: list[RunState], older_than_seconds: int) -> list[RunRecord]:
        from datetime import UTC, datetime, timedelta

        cutoff = datetime.now(UTC) - timedelta(seconds=older_than_seconds)
        return self._runs.stale(states, cutoff)


@dataclass
class Harness:
    """Gateway, M2, M3 and M11 as separate FastAPI apps joined by real HTTP clients."""

    client: TestClient
    profile: ProfileContainer
    orch: OrchestratorContainer
    profile_client: TestClient
    orch_client: TestClient
    gateway: GatewayContainer
    engine: Engine
    sessions: sessionmaker[Session]

    @property
    def runs(self) -> SqlRunRepository:
        return self.profile.runs

    @property
    def cache(self) -> Any:
        return self.profile.cache

    def register(
        self, email: str = "student@example.com", password: str = PASSWORD
    ) -> dict[str, str]:
        body = {"email": email, "password": password}
        assert self.client.post("/auth/register", json=body).status_code == 201
        token = self.client.post("/auth/login", json=body).json()["access_token"]
        return {"Authorization": f"Bearer {token}"}

    def with_profile(self, email: str = "student@example.com") -> dict[str, str]:
        headers = self.register(email)
        assert self.client.put("/profile", json=PROFILE, headers=headers).status_code == 200
        return headers

    def submit(
        self,
        headers: dict[str, str],
        text: str,
        *,
        idea_id: str | None = None,
        key: str | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"idea_text": text}
        if idea_id is not None:
            body["idea_id"] = idea_id
        extra = {"Idempotency-Key": key} if key else {}
        response = self.client.post("/validate", json=body, headers={**headers, **extra})
        assert response.status_code == 202, response.text
        accepted: dict[str, Any] = response.json()
        return accepted

    def wait(self, headers: dict[str, str], run_id: str, timeout: float = 15) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            run: dict[str, Any] = self.client.get(f"/runs/{run_id}", headers=headers).json()
            if run["status"] in {"succeeded", "failed", "cancelled"}:
                return run
            time.sleep(0.02)
        raise AssertionError("run did not finish")

    def validate(self, headers: dict[str, str], text: str) -> dict[str, Any]:
        return self.wait(headers, self.submit(headers, text)["run_id"])


def split_overrides(
    overrides: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Route each override to the settings class that defines it."""
    profile_fields = set(ProfileSettings.model_fields)
    orch_fields = set(OrchestratorSettings.model_fields)
    gateway_fields = set(GatewaySettings.model_fields)
    profile: dict[str, Any] = {}
    orch: dict[str, Any] = {}
    gateway: dict[str, Any] = {}
    for key, value in overrides.items():
        if key in gateway_fields and key not in {"log_level"}:
            gateway[key] = value
        elif key in orch_fields:
            orch[key] = value
        elif key in profile_fields:
            profile[key] = value
        else:
            raise KeyError(key)
    return profile, orch, gateway


@pytest.fixture
def make_harness(tmp_path: Path) -> Iterator[Callable[..., Harness]]:
    stack = ExitStack()
    counter = iter(range(1000))

    def factory(
        *,
        evidence: EvidenceProvider | None = None,
        agents: list[ValidationAgent] | None = None,
        scorer_identity: ScorerIdentity | None = None,
        verdict_client: VerdictClient | None = None,
        cache: Cache | None = None,
        discovery_http: httpx2.AsyncClient | None = None,
        critic_http: httpx2.AsyncClient | None = None,
        **overrides: Any,
    ) -> Harness:
        profile_over, orch_over, gateway_over = split_overrides(overrides)
        database_url = profile_over.pop(
            "database_url", f"sqlite:///{tmp_path / f'db{next(counter)}.sqlite'}"
        )
        profile_settings = ProfileSettings(
            database_url=database_url,
            auth_secret=AUTH_SECRET,  # type: ignore[arg-type]
            internal_token=INTERNAL_TOKEN,  # type: ignore[arg-type]
            **{"password_time_cost": 1, "password_memory_kib": 1024} | profile_over,
        )
        engine = create_db_engine(profile_settings.database_url.get_secret_value())
        Base.metadata.create_all(engine)
        profile = build_profile_container(profile_settings, engine=engine, cache=cache)
        profile_http = stack.enter_context(
            TestClient(profile_app(profile_settings, container=profile))
        )

        internal = InternalClient(profile_http, INTERNAL_TOKEN)
        orch_settings = OrchestratorSettings(
            internal_token=INTERNAL_TOKEN,  # type: ignore[arg-type]
            **{
                "mock_markers_enabled": True,
                "retry_backoff_seconds": 0,
                "scorer_timeout_seconds": 1,
                "recovery_interval_seconds": 3600,
            }
            | orch_over,
        )
        orch = build_orchestrator_container(
            orch_settings,
            store=HttpRunStore(internal),
            cache=HttpScoringCache(internal),
            verdict_client=verdict_client or real_verdict_client(),
            evidence=evidence,
            agents=agents,
            scorer_identity=scorer_identity,
            discovery_http=discovery_http,
            critic_http=critic_http,
        )
        orch_http = stack.enter_context(TestClient(orchestrator_app(orch_settings, container=orch)))

        gateway_settings = GatewaySettings(
            profile_url="http://profile",
            orchestrator_url="http://orchestrator",
            internal_token=INTERNAL_TOKEN,  # type: ignore[arg-type]
            **{
                "auth_rate_limit_per_minute": 1000,
                "login_rate_limit_per_minute": 1000,
                "validate_rate_limit_per_minute": 1000,
                "events_rate_limit_per_minute": 1000,
                "sse_poll_seconds": 0.01,
            }
            | gateway_over,
        )
        gateway = build_container(
            gateway_settings, profile_http=profile_http, orchestrator_http=orch_http
        )
        client = stack.enter_context(TestClient(gateway_app(gateway_settings, container=gateway)))
        from services.profile.db import create_session_factory

        return Harness(
            client,
            profile,
            orch,
            profile_http,
            orch_http,
            gateway,
            engine,
            create_session_factory(engine),
        )

    yield factory
    stack.close()


@pytest.fixture
def harness(make_harness: Callable[..., Harness]) -> Harness:
    return make_harness()


__all__ = ["HEADER"]
