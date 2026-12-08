"""Gateway API behaviour: authentication, profiles, ownership, validation and error contracts."""

import json
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import httpx2
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine, create_engine

from services.gateway.main import create_app
from services.gateway.settings import GatewaySettings
from services.orchestrator.verdict_client import HttpVerdictClient
from services.profile.security import TokenService
from services.verdict.main import create_app as verdict_app
from services.verdict.rules import VerdictSettings
from shared.errors import IdempotencyConflict
from shared.internal import HEADER
from shared.schemas.api import ValidateRequest
from tests.conftest import AUTH_SECRET, INTERNAL_TOKEN, PASSWORD, PROFILE, Harness

Make = Callable[..., Harness]
CREDENTIALS = {"email": "Student@Example.com ", "password": PASSWORD}
BROWSER_HEADER = {"X-IdeAxis-Client": "browser"}
HTTPS = "https://testserver"


def test_cookie_auth_onboarding_and_logout(harness: Harness) -> None:
    client = harness.client
    session = HTTPS + "/auth/session"
    draft = {"interests": ["Education"], "skills": ["Python"]}
    assert client.get(HTTPS + "/onboarding").status_code == 401
    assert client.post(session + "/register", json=CREDENTIALS).status_code == 403
    registered = client.post(session + "/register", json=CREDENTIALS, headers=BROWSER_HEADER)
    assert registered.status_code == 201
    assert registered.json()["email"] == "student@example.com"
    assert "access_token" not in registered.json()
    cookie = registered.headers["set-cookie"]
    assert all(flag in cookie for flag in ("HttpOnly", "Secure", "SameSite=strict", "Path=/"))
    assert client.get(session).json()["email"] == "student@example.com"
    assert client.get(HTTPS + "/onboarding").json()["profile_complete"] is False
    assert client.put(HTTPS + "/onboarding", json=draft).status_code == 403
    assert (
        client.put(
            HTTPS + "/profile",
            json=PROFILE,
            headers={
                **BROWSER_HEADER,
                "Sec-Fetch-Site": "cross-site",
            },
        ).status_code
        == 403
    )
    assert client.put(HTTPS + "/onboarding", json=draft, headers=BROWSER_HEADER).json() == draft
    assert client.get(HTTPS + "/onboarding").json()["draft"] == draft
    assert client.put(HTTPS + "/profile", json=PROFILE, headers=BROWSER_HEADER).status_code == 200
    assert client.get(HTTPS + "/onboarding").json() == {
        "schema_version": 1,
        "profile_complete": True,
        "draft": None,
    }
    issued = client.cookies.get("__Host-ideaxis-session")
    assert issued
    assert client.delete(session, headers=BROWSER_HEADER).status_code == 204
    assert client.get(session).json() is None
    assert (
        client.get(HTTPS + "/profile", headers={"Authorization": f"Bearer {issued}"}).status_code
        == 401
    )
    assert client.get(HTTPS + "/profile").status_code == 401
    assert client.post(session, json=CREDENTIALS, headers=BROWSER_HEADER).status_code == 200
    assert client.get(HTTPS + "/profile").status_code == 200


def code(response: object) -> str:
    return response.json()["error"]["code"]  # type: ignore[attr-defined,no-any-return]


def test_validate_clarification_is_owned_persisted_and_redacted(harness: Harness) -> None:
    owner = harness.with_profile()
    other = harness.register("other@example.com")
    run_id = harness.submit(owner, "A mobile app")["run_id"]
    path = f"/runs/{run_id}"
    for _ in range(100):
        run = harness.client.get(path, headers=owner).json()
        if run["status"] == "waiting_for_answer":
            break
        time.sleep(0.025)
    assert run["status"] == "waiting_for_answer"
    assert "specific problem" in run["clarification_question"]
    answer = {"answer": "Volunteer tutors need to match study sessions to school timetables."}
    assert harness.client.post(path + "/clarification", json=answer).status_code == 401
    assert (
        harness.client.post(path + "/clarification", headers=other, json=answer).status_code == 404
    )
    assert (
        harness.client.post(
            path + "/clarification", headers=owner, json={"answer": " "}
        ).status_code
        == 422
    )
    assert (
        harness.client.post(path + "/clarification", headers=owner, json=answer).status_code == 204
    )
    assert harness.wait(owner, run_id)["status"] == "succeeded"
    assert (
        harness.client.post(path + "/clarification", headers=owner, json=answer).status_code == 204
    )
    changed = {"answer": "This is a different answer."}
    assert (
        harness.client.post(path + "/clarification", headers=owner, json=changed).status_code == 409
    )
    assert answer["answer"] not in harness.client.get(path + "/trace", headers=owner).text
    assert answer["answer"] not in harness.client.get(path, headers=owner).text


def test_improvement_rejects_a_stale_base_and_preserves_versions(harness: Harness) -> None:
    owner = harness.with_profile()
    first = harness.submit(owner, "Campus tutoring scheduling")
    idea = first["idea_id"]
    changed = {
        "idea_id": idea,
        "base_version": 1,
        "idea_text": "Campus tutoring for first-year students",
    }
    key = {**owner, "Idempotency-Key": "improve-v1"}
    second = harness.client.post("/validate", headers=key, json=changed)
    assert second.status_code == 202 and second.json()["idea_version"] == 2
    retry = harness.client.post("/validate", headers=key, json=changed)
    assert retry.json()["run_id"] == second.json()["run_id"]
    changed["idea_text"] = "An edit based on an outdated verdict"
    assert harness.client.post("/validate", headers=owner, json=changed).status_code == 409
    assert (
        code(harness.client.post("/validate", headers=owner, json=changed))
        == "idea_version_conflict"
    )
    versions = harness.client.get(f"/ideas/{idea}/versions", headers=owner).json()["versions"]
    assert [v["version"]["version"] for v in versions] == [1, 2]


def test_concurrent_validate_idempotency_keeps_losing_edits_out_of_history(
    harness: Harness,
) -> None:
    owner = harness.with_profile()
    user_id = harness.client.get("/profile", headers=owner).json()["user_id"]
    first = harness.submit(owner, "Campus tutoring scheduling")
    idea = first["idea_id"]

    def edit(text: str) -> str:
        try:
            return harness.profile.validation.submit(
                user_id, ValidateRequest(idea_id=idea, idea_text=text), "shared-request-key"
            ).run.id
        except IdempotencyConflict:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as workers:
        outcomes = list(
            workers.map(edit, ("Revision by first browser", "Revision by second browser"))
        )
    assert outcomes.count("conflict") == 1
    versions = harness.client.get(f"/ideas/{idea}/versions", headers=owner).json()["versions"]
    assert [v["version"]["version"] for v in versions] == [1, 2]


def test_register_and_login(harness: Harness) -> None:
    client = harness.client
    registered = client.post("/auth/register", json=CREDENTIALS)
    assert registered.status_code == 201
    body = registered.json()
    assert body["email"] == "student@example.com"
    assert "password" not in json.dumps(body) and "hash" not in json.dumps(body)

    login = client.post("/auth/login", json=CREDENTIALS)
    assert login.status_code == 200
    token = login.json()
    assert token["token_type"] == "bearer" and token["expires_in"] == 3600
    assert client.get("/profile", headers={"Authorization": f"Bearer {token['access_token']}"})


def test_duplicate_registration_is_a_conflict(harness: Harness) -> None:
    harness.client.post("/auth/register", json=CREDENTIALS)
    again = harness.client.post(
        "/auth/register", json={**CREDENTIALS, "email": "student@example.com"}
    )
    assert again.status_code == 409 and code(again) == "email_taken"


@pytest.mark.parametrize(
    "body",
    [
        {"email": "not-an-email", "password": PASSWORD},
        {"email": "a@b.co", "password": "short"},
        {"email": "a@b.co", "password": "x" * 129},
        {"email": "a@b.co"},
        {"email": "a@b.co", "password": PASSWORD, "role": "admin"},
        {},
    ],
)
def test_registration_rejects_invalid_input(harness: Harness, body: dict[str, str]) -> None:
    response = harness.client.post("/auth/register", json=body)
    assert response.status_code == 422 and response.json() == {"error": {"code": "invalid_request"}}


def test_login_failures_are_indistinguishable(harness: Harness) -> None:
    harness.client.post("/auth/register", json=CREDENTIALS)
    wrong_password = harness.client.post(
        "/auth/login", json={"email": "student@example.com", "password": "wrong password!"}
    )
    unknown = harness.client.post(
        "/auth/login", json={"email": "nobody@example.com", "password": PASSWORD}
    )
    assert wrong_password.status_code == unknown.status_code == 401
    assert wrong_password.json() == unknown.json() == {"error": {"code": "invalid_credentials"}}


def test_passwords_are_stored_hashed_and_never_logged(
    make_harness: Make, capsys: pytest.CaptureFixture[str]
) -> None:
    harness = make_harness()
    harness.client.post("/auth/register", json=CREDENTIALS)
    harness.client.post("/auth/login", json=CREDENTIALS)
    harness.client.post("/auth/login", json={**CREDENTIALS, "password": "wrong password!"})
    with harness.engine.connect() as connection:
        stored = connection.exec_driver_sql("SELECT password_hash FROM users").scalar_one()
    assert stored.startswith("$argon2id$") and PASSWORD not in stored
    output = capsys.readouterr()
    assert PASSWORD not in output.err + output.out and "wrong password!" not in output.err


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/profile"),
        ("PUT", "/profile"),
        ("POST", "/validate"),
        ("GET", "/runs/run_x"),
        ("GET", "/runs/run_x/events"),
        ("GET", "/ideas"),
        ("GET", "/ideas/idea_x/versions"),
    ],
)
def test_protected_routes_require_a_token(harness: Harness, method: str, path: str) -> None:
    response = harness.client.request(method, path)
    assert response.status_code == 401
    assert response.json() == {"error": {"code": "unauthenticated"}}
    assert response.headers["www-authenticate"] == "Bearer"


def test_invalid_expired_and_forged_tokens_are_rejected(harness: Harness) -> None:
    harness.register()
    now = datetime.now(UTC)
    expired = TokenService(AUTH_SECRET, 60, clock=lambda: now - timedelta(hours=2)).issue("u_x")
    forged = TokenService("another-secret-" + "y" * 32, 60).issue("u_x")
    unknown_user = TokenService(AUTH_SECRET, 60).issue("u_deleted")
    for token in ("garbage", expired, forged, unknown_user, ""):
        response = harness.client.get("/profile", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 401, token
        assert code(response) == "unauthenticated"
    wrong_scheme = harness.client.get("/profile", headers={"Authorization": "Basic abc"})
    assert wrong_scheme.status_code == 401


def test_profile_lifecycle_and_versioning(harness: Harness) -> None:
    headers = harness.register()
    client = harness.client
    missing = client.get("/profile", headers=headers)
    assert missing.status_code == 404 and code(missing) == "not_found"

    created = client.put("/profile", json=PROFILE, headers=headers)
    assert created.status_code == 200 and created.json()["version"] == 1
    unchanged = client.put("/profile", json=PROFILE, headers=headers)
    assert unchanged.json()["version"] == 1
    updated = client.put("/profile", json={**PROFILE, "team_size": 3}, headers=headers)
    assert updated.json()["version"] == 2 and updated.json()["team_size"] == 3
    assert client.get("/profile", headers=headers).json()["goal"] == "portfolio"


@pytest.mark.parametrize(
    "change",
    [
        {"hours_per_week": -1},
        {"hours_per_week": 169},
        {"team_size": 0},
        {"weeks_available": "many"},
        {"goal": "fame"},
        {"compute": "quantum"},
        {"skills": ["x"] * 51},
        {"user_id": "u_someone_else"},
        {"version": 99},
    ],
)
def test_profile_rejects_invalid_input(harness: Harness, change: dict[str, object]) -> None:
    headers = harness.register()
    response = harness.client.put("/profile", json={**PROFILE, **change}, headers=headers)
    assert response.status_code == 422 and code(response) == "invalid_request"


def test_users_cannot_read_or_change_each_others_resources(harness: Harness) -> None:
    client = harness.client
    alice = harness.with_profile("alice@example.com")
    bob = harness.with_profile("bob@example.com")
    accepted = harness.submit(alice, "Alice private idea")
    harness.wait(alice, accepted["run_id"])

    [idea] = client.get("/ideas", headers=alice).json()["items"]
    assert idea["idea"]["id"] == accepted["idea_id"]
    assert datetime.fromisoformat(idea["updated_at"]) > datetime.fromisoformat(idea["created_at"])

    assert client.get(f"/runs/{accepted['run_id']}", headers=bob).status_code == 404
    assert client.get(f"/runs/{accepted['run_id']}/events", headers=bob).status_code == 404
    assert client.get(f"/ideas/{accepted['idea_id']}/versions", headers=bob).status_code == 404
    assert client.get("/ideas", headers=bob).json()["items"] == []
    foreign = client.post(
        "/validate",
        json={"idea_text": "hijack", "idea_id": accepted["idea_id"]},
        headers=bob,
    )
    assert foreign.status_code == 404 and code(foreign) == "not_found"
    # Another user's profile is never exposed or modified through the profile routes.
    client.put("/profile", json={**PROFILE, "team_size": 5}, headers=bob)
    assert client.get("/profile", headers=alice).json()["team_size"] == PROFILE["team_size"]
    # The owner is unaffected and the missing and foreign cases look identical.
    assert client.get(f"/runs/{accepted['run_id']}", headers=alice).status_code == 200
    missing = client.get("/runs/run_does_not_exist", headers=bob)
    assert missing.json() == client.get(f"/runs/{accepted['run_id']}", headers=bob).json()


def test_idempotency_keys_are_scoped_to_the_user(harness: Harness) -> None:
    alice = harness.with_profile("alice@example.com")
    bob = harness.with_profile("bob@example.com")
    first = harness.submit(alice, "idea a", key="shared-key")
    second = harness.submit(bob, "idea b", key="shared-key")
    assert first["run_id"] != second["run_id"]


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"idea_text": ""},
        {"idea_text": "x" * 4097},
        {"idea_text": "ok", "idea_id": "bad id!"},
        {"idea_text": "ok", "extra": 1},
    ],
)
def test_validate_rejects_invalid_input(harness: Harness, body: dict[str, object]) -> None:
    headers = harness.with_profile()
    response = harness.client.post("/validate", json=body, headers=headers)
    assert response.status_code == 422 and code(response) == "invalid_request"


@pytest.mark.parametrize("path", ["/runs/bad id", "/runs/%00", "/ideas/!!/versions"])
def test_malformed_identifiers_are_rejected(harness: Harness, path: str) -> None:
    headers = harness.register()
    response = harness.client.get(path, headers=headers)
    assert response.status_code in {404, 422}
    assert set(response.json()) == {"error"}


def test_auth_endpoints_are_rate_limited(make_harness: Make) -> None:
    harness = make_harness(auth_rate_limit_per_minute=3)
    statuses = [
        harness.client.post("/auth/login", json={"email": "a@b.co", "password": "x"}).status_code
        for _ in range(5)
    ]
    assert statuses == [401, 401, 401, 429, 429]
    blocked = harness.client.post("/auth/login", json={"email": "a@b.co", "password": "x"})
    assert blocked.json() == {"error": {"code": "rate_limited"}}
    assert blocked.headers["retry-after"] == "60"


def test_validate_is_rate_limited_per_user(make_harness: Make) -> None:
    harness = make_harness(validate_rate_limit_per_minute=2)
    alice = harness.with_profile("alice@example.com")
    bob = harness.with_profile("bob@example.com")
    codes = [
        harness.client.post("/validate", json={"idea_text": f"i{n}"}, headers=alice).status_code
        for n in range(3)
    ]
    assert codes == [202, 202, 429]
    assert harness.client.post("/validate", json={"idea_text": "b"}, headers=bob).status_code == 202


def test_probes_and_error_envelopes_survive_the_new_routes(harness: Harness) -> None:
    client = harness.client
    assert client.get("/health").json() == {"status": "ok", "service": "gateway"}
    assert client.get("/ready").json() == {"status": "ready", "service": "gateway"}
    assert client.get("/missing").json() == {"error": {"code": "not_found"}}
    assert client.get("/auth/login").status_code == 405


def test_readiness_reports_an_unavailable_database(harness: Harness) -> None:
    harness.profile.engine = _broken_engine()
    response = harness.client.get("/ready")
    assert response.status_code == 503 and response.json() == {"error": {"code": "not_ready"}}
    assert harness.client.get("/health").status_code == 200


def _broken_engine() -> Engine:
    return create_engine("sqlite:////nonexistent-directory/db.sqlite")


def test_openapi_documents_the_public_routes_and_error_envelope(harness: Harness) -> None:
    schema = harness.client.get("/openapi.json").json()
    expected = {
        "/auth/register",
        "/auth/login",
        "/profile",
        "/validate",
        "/runs/{run_id}",
        "/runs/{run_id}/events",
        "/ideas",
        "/ideas/{idea_id}/versions",
    }
    assert expected <= set(schema["paths"])
    assert "401" in schema["paths"]["/profile"]["get"]["responses"]


def test_application_mode_requires_urls_and_a_strong_internal_token() -> None:
    with pytest.raises(ValueError):
        GatewaySettings(profile_url="http://profile")
    with pytest.raises(ValueError):
        GatewaySettings(
            profile_url="http://profile",
            orchestrator_url="http://orchestrator",
            internal_token=SecretStr("short"),
        )


def test_without_a_profile_url_the_gateway_serves_only_probes() -> None:
    with TestClient(create_app(GatewaySettings())) as client:
        assert client.get("/ready").status_code == 200
        assert client.post("/auth/login", json={}).status_code == 404


def test_owned_verdict_projection_and_revised_version(make_harness: Make) -> None:
    service = verdict_app(VerdictSettings(internal_token=SecretStr(INTERNAL_TOKEN)))
    m11 = HttpVerdictClient(
        httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=service),
            base_url="http://verdict",
            headers={HEADER: INTERNAL_TOKEN},
        )
    )
    harness = make_harness(verdict_client=m11)
    owner = harness.with_profile("projection@example.com")
    other = harness.with_profile("other-projection@example.com")
    original = harness.submit(owner, "[mock:pivot] A revision planner for students.")
    run_id, idea_id = original["run_id"], original["idea_id"]
    result = harness.wait(owner, run_id, timeout=30)
    assert result["status"] == "succeeded"
    path = f"/runs/{run_id}/evaluations/{idea_id}"
    assert harness.client.get(path).status_code == 401
    assert harness.client.get(path, headers=other).status_code == 404
    assert harness.client.get(path + "/what-if", headers=other).status_code == 404
    assert harness.client.get(f"/runs/{run_id}/telemetry", headers=other).status_code == 404
    detail = harness.client.get(path, headers=owner).raise_for_status().json()
    assert detail["verdict"] == result["verdict"]
    assert detail["evidence"] and not detail["challenge_available"]
    projection = harness.client.get(path + "/what-if", headers=owner).raise_for_status().json()
    assert projection["current"] == detail["verdict"]
    assert projection["projected"]["verdict"] == "GO"
    telemetry = (
        harness.client.get(f"/runs/{run_id}/telemetry", headers=owner).raise_for_status().json()
    )
    assert telemetry["trace"]["items"]
    budget = telemetry["budget"]
    assert budget["reserved"]["steps"] > 0
    revised = harness.submit(owner, "[mock:go] A focused revision planner.", idea_id=idea_id)
    assert revised["idea_version"] == 2
    assert harness.wait(owner, revised["run_id"], timeout=30)["status"] == "succeeded"
    assert harness.client.get(path, headers=owner).json()["version"]["version"] == 1
    versions = harness.client.get(f"/ideas/{idea_id}/versions", headers=owner).json()["versions"]
    assert len(versions) == 2
