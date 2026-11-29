from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from shared.schemas.ideas import EvidenceItem, IdeaCard, IdeaVersion, StudentProfile
from shared.schemas.runs import ProgressEvent, RunStatus, TraceRecord
from shared.schemas.verdict import DimensionScore, VerdictRequest


def test_wire_round_trip(request_data: VerdictRequest) -> None:
    serialized = request_data.model_dump_json()
    assert '"schema_version":1' in serialized
    assert '"goal":"portfolio"' in serialized
    assert VerdictRequest.model_validate_json(serialized) == request_data


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("schema_version", 2),
        ("hours_per_week", -1),
        ("hours_per_week", "10"),
        ("team_size", 0),
        ("compute", "cluster"),
        ("user_id", " "),
        ("unknown", "value"),
    ],
)
def test_profile_constraints(request_data: VerdictRequest, field: str, value: object) -> None:
    with pytest.raises(ValidationError):
        StudentProfile.model_validate(request_data.profile.model_dump() | {field: value})


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("evidence_id", "different_card#c0"),
        ("url", "file:///example"),
        ("retrieved_at", "2026-11-29T00:00:00"),
    ],
)
def test_evidence_constraints(request_data: VerdictRequest, field: str, value: object) -> None:
    with pytest.raises(ValidationError):
        EvidenceItem.model_validate(request_data.evidence[0].model_dump() | {field: value})


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("confidence", 1.1),
        ("score", 5.01),
        ("score", float("nan")),
        ("evidence_ids", []),
        ("evidence_ids", ["card_0#c0", "card_0#c0"]),
    ],
)
def test_dimension_validation(request_data: VerdictRequest, field: str, value: object) -> None:
    with pytest.raises(ValidationError):
        DimensionScore.model_validate(request_data.scores[0].model_dump() | {field: value})


def test_verdict_request_cross_record_checks(request_data: VerdictRequest) -> None:
    data = request_data.model_dump()
    with pytest.raises(ValidationError, match="one score per dimension"):
        VerdictRequest.model_validate(data | {"scores": [request_data.scores[0]] * 2})
    with pytest.raises(ValidationError, match="must resolve"):
        VerdictRequest.model_validate(data | {"evidence": []})
    with pytest.raises(ValidationError, match="evidence ids must be unique"):
        VerdictRequest.model_validate(data | {"evidence": [request_data.evidence[0]] * 2})
    evidence = request_data.evidence.copy()
    evidence[2] = evidence[2].model_copy(update={"url": evidence[1].url})
    with pytest.raises(ValidationError, match="multiple independent sources"):
        VerdictRequest.model_validate(data | {"evidence": evidence})
    evidence[2] = request_data.evidence[2].model_copy(
        update={"independent_source_id": evidence[0].independent_source_id}
    )
    with pytest.raises(ValidationError, match="single canonical platform"):
        VerdictRequest.model_validate(data | {"evidence": evidence})


def test_idea_card_dates_and_idea_version_number() -> None:
    card = {
        "id": "card_8f21",
        "name": "Example",
        "summary": "A tool",
        "problem": "Exports are slow",
        "customer": "Analysts",
        "niche_tags": ["devtools"],
        "stage": "seed",
        "source": "hackernews",
        "url": "https://example.org/item",
        "published_at": "2026-11-10",
        "fetched_at": "2026-11-29",
        "text": "Cleaned public text",
    }
    assert IdeaCard.model_validate(card).funding_usd is None
    with pytest.raises(ValidationError, match="publication"):
        IdeaCard.model_validate(card | {"published_at": "2026-11-30"})
    with pytest.raises(ValidationError):
        IdeaVersion.model_validate(
            {"idea_id": "idea_5", "version": 0, "text": "Idea", "created_at": datetime.now(UTC)}
        )


def test_trace_run_and_progress_validation() -> None:
    ts = "2026-11-29T12:00:00Z"
    trace = {
        "run_id": "run_90",
        "step_id": 12,
        "parent_step": 9,
        "agent": "competition_scorer",
        "kind": "llm_call",
        "latency_ms": 930,
        "model": "scorer-lora@v2",
        "ts": ts,
    }
    assert TraceRecord.model_validate(trace).model_dump(mode="json")["ts"] == ts
    with pytest.raises(ValidationError):
        TraceRecord.model_validate(trace | {"cost_usd": -0.01})
    run = {"run_id": "run_90", "workflow": "validate", "status": "queued", "updated_at": ts}
    assert RunStatus.model_validate(run).run_id == trace["run_id"]
    with pytest.raises(ValidationError):
        RunStatus.model_validate(run | {"status": "unknown"})
    event = {
        "run_id": "run_90",
        "sequence": 1,
        "kind": "approval",
        "ts": ts,
        "status": "waiting_for_approval",
        "estimated_cost_usd": 0.02,
        "action_id": "action_1",
    }
    assert ProgressEvent.model_validate(event).action_id == "action_1"
    with pytest.raises(ValidationError):
        ProgressEvent.model_validate(event | {"sequence": 0})
