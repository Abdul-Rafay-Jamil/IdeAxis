import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from services.verdict.main import create_app
from services.verdict.rules import VerdictSettings
from shared.http import ErrorEnvelope
from shared.internal import HEADER
from shared.schemas.verdict import Decision, Stability, Verdict, VerdictRequest
from shared.schemas.verdict_analysis import AnalyzedVerdict, ChallengeResult, WhatIfResult

TOKEN = "test-verdict-analysis-" * 2


def test_legacy_and_detailed_verdict_wire_shapes(example_payload: dict[str, object]) -> None:
    with TestClient(create_app(VerdictSettings(internal_token=SecretStr(TOKEN)))) as client:
        headers = {HEADER: TOKEN}
        legacy = client.post("/verdict", json=example_payload, headers=headers)
        detailed = client.post("/verdict?analysis=true", json=example_payload, headers=headers)
    assert legacy.status_code == detailed.status_code == 200
    base = Verdict.model_validate_json(legacy.content)
    analysis = AnalyzedVerdict.model_validate_json(detailed.content)
    assert analysis.stability == Stability.BORDERLINE
    assert len(analysis.sensitivity_scenarios) == 14
    assert analysis.model_dump(exclude={"sensitivity_scenarios"}) == base.model_dump()


def test_challenge_and_whatif_round_trip(example_payload: dict[str, object]) -> None:
    body = {
        "baseline": example_payload,
        "accepted_objections": [
            {
                "objection_id": "obj_demo",
                "critic_review_id": "review_demo",
                "disposition": "accepted",
                "dimension": "feasibility",
                "reason": "Synthetic objection.",
                "evidence_ids": ["card_0#c0"],
            }
        ],
    }
    with TestClient(create_app(VerdictSettings(internal_token=SecretStr(TOKEN)))) as client:
        headers = {HEADER: TOKEN}
        challenged = client.post("/challenge", json=body, headers=headers)
        whatif = client.post("/whatif", json=example_payload, headers=headers)
    assert challenged.status_code == whatif.status_code == 200
    assert (
        ChallengeResult.model_validate_json(challenged.content).adjusted.verdict == Decision.PIVOT
    )
    assert WhatIfResult.model_validate_json(whatif.content).current.verdict == Decision.GO


def test_legacy_pivot_includes_compatible_hypothetical_summary(
    example_payload: dict[str, object],
) -> None:
    request = VerdictRequest.model_validate(example_payload)
    for item in request.scores:
        item.score = 3.4
    with TestClient(create_app()) as client:
        response = client.post("/verdict", json=request.model_dump(mode="json"))
    result = Verdict.model_validate_json(response.content)
    assert result.verdict == Decision.PIVOT and result.score == 68
    assert result.what_would_make_go is not None
    (suggestion,) = result.what_would_make_go
    assert "feasibility to 3.8" in suggestion.change
    assert suggestion.new_verdict == Decision.GO and suggestion.new_score == 70


@pytest.mark.parametrize("path", ["/verdict?analysis=true", "/challenge", "/whatif"])
def test_analysis_requires_authentication(path: str, example_payload: dict[str, object]) -> None:
    body = (
        {
            "baseline": example_payload,
            "accepted_objections": [
                {
                    "objection_id": "obj",
                    "critic_review_id": "review",
                    "disposition": "accepted",
                    "dimension": "risk",
                    "evidence_ids": ["card_0#c0"],
                    "reason": "Synthetic objection.",
                }
            ],
        }
        if path == "/challenge"
        else example_payload
    )
    with TestClient(create_app(VerdictSettings(internal_token=SecretStr(TOKEN)))) as client:
        missing = client.post(path, json=body)
        wrong = client.post(path, json=body, headers={HEADER: "invalid"})
    with TestClient(create_app(VerdictSettings(internal_token=None))) as client:
        unconfigured = client.post(path, json=body, headers={HEADER: TOKEN})
    for response in (missing, wrong, unconfigured):
        assert response.status_code == 401
        assert ErrorEnvelope.model_validate_json(response.content).error.code == "unauthenticated"


@pytest.mark.parametrize("path", ["/challenge", "/whatif"])
def test_analysis_openapi_and_invalid_request(path: str) -> None:
    with TestClient(create_app(VerdictSettings(internal_token=SecretStr(TOKEN)))) as client:
        spec = client.get("/openapi.json").json()["paths"][path]["post"]
        response = client.post(path, json={"private": "redact me"}, headers={HEADER: TOKEN})
    assert response.status_code == 422
    assert ErrorEnvelope.model_validate_json(response.content).error.code == "invalid_request"
    assert "redact me" not in response.text
    for status in ("401", "422"):
        content = spec["responses"][status]["content"]["application/json"]
        assert content["schema"]["$ref"] == "#/components/schemas/ErrorEnvelope"
