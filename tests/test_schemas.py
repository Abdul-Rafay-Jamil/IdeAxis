from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from services.verdict.engine import evaluate
from services.verdict.rules import VerdictSettings
from shared.schemas.ideas import EvidenceItem, IdeaCard, IdeaVersion, StudentProfile
from shared.schemas.runs import ProgressEvent, RunStatus, TraceRecord
from shared.schemas.verdict import DimensionScore, Verdict, VerdictRequest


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


@pytest.fixture
def completed_verdict(request_data: VerdictRequest, rules: VerdictSettings) -> Verdict:
    return evaluate(request_data, rules)


@pytest.fixture
def run_status_payload(completed_verdict: Verdict) -> dict[str, object]:
    return {
        "run_id": completed_verdict.run_id,
        "workflow": "validate",
        "status": "succeeded",
        "updated_at": "2026-11-29T12:00:00Z",
    }


def test_successful_validate_carries_its_own_verdict(
    run_status_payload: dict[str, object], completed_verdict: Verdict
) -> None:
    run = RunStatus.model_validate(run_status_payload | {"verdict": completed_verdict})
    assert RunStatus.model_validate_json(run.model_dump_json()).verdict == completed_verdict
    with pytest.raises(ValidationError, match="must belong to the run"):
        RunStatus.model_validate(
            run_status_payload | {"run_id": "another_run", "verdict": completed_verdict}
        )


def test_successful_discover_can_be_empty_or_contain_child_verdicts(
    run_status_payload: dict[str, object], completed_verdict: Verdict
) -> None:
    discover = run_status_payload | {"run_id": "discover_run", "workflow": "discover"}
    assert RunStatus.model_validate(discover | {"ranked_ideas": []}).ranked_ideas == []
    ranked = {
        "idea_id": completed_verdict.idea_id,
        "title": "Ranked example",
        "reason": "Fits the profile",
        "verdict": completed_verdict,
    }
    run = RunStatus.model_validate(discover | {"ranked_ideas": [ranked]})
    assert run.ranked_ideas is not None
    assert run.ranked_ideas[0].verdict.run_id == completed_verdict.run_id
    with pytest.raises(ValidationError, match="must belong to the idea"):
        RunStatus.model_validate(
            discover | {"ranked_ideas": [ranked | {"idea_id": "another_idea"}]}
        )


@pytest.mark.parametrize(
    "patch",
    [
        {},
        {"ranked_ideas": []},
        {"workflow": "discover"},
        {"workflow": "discover", "verdict": True},
        {"ranked_ideas": [], "verdict": True},
        {"status": "running", "verdict": True},
        {"status": "failed", "error": "Storage error", "verdict": True},
        {"status": "failed"},
        {"status": "cancelled", "ranked_ideas": []},
        {"status": "succeeded", "error": "Unexpected error", "verdict": True},
    ],
)
def test_run_status_rejects_incompatible_results_or_errors(
    run_status_payload: dict[str, object], completed_verdict: Verdict, patch: dict[str, object]
) -> None:
    updates = {
        key: completed_verdict if key == "verdict" else value for key, value in patch.items()
    }
    with pytest.raises(ValidationError):
        RunStatus.model_validate(run_status_payload | updates)


def test_failed_and_cancelled_run_statuses(run_status_payload: dict[str, object]) -> None:
    failed = RunStatus.model_validate(
        run_status_payload | {"status": "failed", "error": "Storage error"}
    )
    assert failed.error == "Storage error" and failed.verdict is None
    cancelled = RunStatus.model_validate(run_status_payload | {"status": "cancelled"})
    assert cancelled.error is None and cancelled.verdict is None
