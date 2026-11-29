import json

import pytest
from fastapi.testclient import TestClient

from services.gateway.main import create_app as gateway_app
from services.verdict.main import create_app as verdict_app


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
        result = client.get("/failing")
    assert result.status_code == 500
    assert result.json() == {"error": {"code": "internal_error"}}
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
