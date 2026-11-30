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

from services.gateway.container import Container, build_container
from services.gateway.main import create_app
from services.gateway.settings import GatewaySettings
from services.orchestrator.ports import EvidenceProvider, ValidationAgent, VerdictClient
from services.orchestrator.verdict_client import HttpVerdictClient
from services.profile.cache import Cache
from services.profile.db import Base, create_db_engine
from services.verdict.main import create_app as verdict_app
from services.verdict.rules import VerdictSettings
from shared.schemas.verdict import VerdictRequest

WORKED_EXAMPLE = Path(__file__).parent / "fixtures" / "portfolio-verdict.json"
AUTH_SECRET = "test-secret-" + "x" * 32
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


@dataclass
class Harness:
    client: TestClient
    container: Container
    engine: Engine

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

    def wait(self, headers: dict[str, str], run_id: str, timeout: float = 10) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            run: dict[str, Any] = self.client.get(f"/runs/{run_id}", headers=headers).json()
            if run["status"] in {"succeeded", "failed", "cancelled"}:
                return run
            time.sleep(0.02)
        raise AssertionError("run did not finish")

    def validate(self, headers: dict[str, str], text: str) -> dict[str, Any]:
        return self.wait(headers, self.submit(headers, text)["run_id"])


@pytest.fixture
def make_harness(tmp_path: Path) -> Iterator[Callable[..., Harness]]:
    stack = ExitStack()
    counter = iter(range(1000))

    def factory(
        *,
        evidence: EvidenceProvider | None = None,
        agents: list[ValidationAgent] | None = None,
        verdict_client: VerdictClient | None = None,
        cache: Cache | None = None,
        **overrides: Any,
    ) -> Harness:
        values: dict[str, Any] = {
            "database_url": f"sqlite:///{tmp_path / f'db{next(counter)}.sqlite'}",
            "auth_secret": AUTH_SECRET,
            "password_time_cost": 1,
            "password_memory_kib": 1024,
            "retry_backoff_seconds": 0,
            "scorer_timeout_seconds": 1,
            "sse_poll_seconds": 0.01,
            "auth_rate_limit_per_minute": 1000,
            "validate_rate_limit_per_minute": 1000,
        } | overrides
        settings = GatewaySettings(**values)
        engine = create_db_engine(settings.database_url.get_secret_value())  # type: ignore[union-attr]
        Base.metadata.create_all(engine)
        container = build_container(
            settings,
            engine=engine,
            cache=cache,
            verdict_client=verdict_client or real_verdict_client(),
            evidence=evidence,
            agents=agents,
        )
        client = stack.enter_context(TestClient(create_app(settings, container=container)))
        return Harness(client, container, engine)

    yield factory
    stack.close()


@pytest.fixture
def harness(make_harness: Callable[..., Harness]) -> Harness:
    return make_harness()
