import json
from collections.abc import Callable

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import HttpUrl, SecretStr

from services.gateway.main import create_app as gateway_app
from services.verdict.main import create_app as verdict_app
from services.verdict.rules import VerdictSettings
from shared.internal import HEADER
from shared.schemas.verdict import VerdictRequest


def test_gateway_probes_and_error(capsys: pytest.CaptureFixture[str]) -> None:
    with TestClient(gateway_app()) as client:
        assert client.get("/health").json() == {"status": "ok", "service": "gateway"}
        assert client.get("/ready").json() == {"status": "ready", "service": "gateway"}
        result = client.get("/missing")
        assert result.status_code == 404
        assert result.json() == {"error": {"code": "not_found"}}
        result = client.post("/health")
        assert result.status_code == 405
        assert result.headers["allow"] == "GET"
    records = [json.loads(line) for line in capsys.readouterr().err.splitlines()]
    assert records[0]["event"] == "service_started"
    assert records[-1]["status"] == 405
    assert "/missing" not in str(records)


def test_unexpected_error_does_not_expose_details(capsys: pytest.CaptureFixture[str]) -> None:
    app = gateway_app()

    @app.get("/failing")
    async def failing() -> None:
        raise RuntimeError("private input")

    with TestClient(app) as client:
        schema = client.get("/openapi.json").json()
        result = client.get("/failing")
    assert result.status_code == 500
    assert result.json() == {"error": {"code": "internal_error"}}
    responses = schema["paths"]["/failing"]["get"]["responses"]
    assert responses["500"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ErrorEnvelope"
    }
    assert "private input" not in capsys.readouterr().err


def test_verdict_service_round_trip(example_payload: dict[str, object]) -> None:
    with TestClient(verdict_app()) as client:
        assert client.get("/ready").json()["service"] == "verdict"
        result = client.post("/verdict", json=example_payload)
        assert result.status_code == 200
        assert result.json()["verdict"] == "GO"
        assert result.json()["score"] == 70.5
        malformed = client.post("/verdict", json={"secret": "should never be in a response"})
        assert malformed.status_code == 422
        assert malformed.json() == {"error": {"code": "invalid_request"}}


def test_configured_verdict_token_protects_calculation_only(
    example_payload: dict[str, object],
) -> None:
    token = "test-token-" * 4
    with TestClient(verdict_app(VerdictSettings(internal_token=SecretStr(token)))) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/ready").status_code == 200
        for headers in ({}, {HEADER: "wrong"}):
            response = client.post("/verdict", json=example_payload, headers=headers)
            assert response.status_code == 401
            assert response.json() == {"error": {"code": "unauthenticated"}}
        response = client.post("/verdict", json=example_payload, headers={HEADER: token})
        assert response.status_code == 200
        assert response.json()["verdict"] == "GO"


@pytest.mark.parametrize("path", ["/health", "/ready"])
@pytest.mark.parametrize("factory", [gateway_app, verdict_app])
def test_probe_openapi_uses_shared_error_envelope(
    factory: Callable[[], FastAPI], path: str
) -> None:
    with TestClient(factory()) as client:
        responses = client.get("/openapi.json").json()["paths"][path]["get"]["responses"]
    assert responses["500"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ErrorEnvelope"
    }
    assert "422" not in responses


def test_verdict_openapi_matches_validation_error() -> None:
    with TestClient(verdict_app()) as client:
        spec = client.get("/openapi.json").json()
        response = client.post("/verdict", json={})
    assert response.status_code == 422
    schema = spec["paths"]["/verdict"]["post"]["responses"]["422"]["content"][
        response.headers["content-type"]
    ]["schema"]
    components = spec["components"]["schemas"]
    envelope = components[schema["$ref"].rsplit("/", 1)[-1]]
    detail_ref = envelope["properties"]["error"]["$ref"]
    detail = components[detail_ref.rsplit("/", 1)[-1]]
    body = response.json()
    assert set(body) == set(envelope["required"]) == {"error"}
    assert set(body["error"]) == set(detail["required"]) == {"code"}
    assert detail["properties"]["code"]["type"] == "string"
    assert body["error"]["code"] == "invalid_request"


def test_verdict_rejects_conflicting_origins_for_one_document(request_data: VerdictRequest) -> None:
    request_data.evidence[1].url = HttpUrl("https://example.org/github/1#first")
    request_data.evidence[2].url = HttpUrl("https://example.org:443/github/1#second")
    with TestClient(verdict_app()) as client:
        response = client.post("/verdict", json=request_data.model_dump(mode="json"))
    assert response.status_code == 422
    assert response.json() == {"error": {"code": "invalid_request"}}
