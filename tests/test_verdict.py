import pytest
from pydantic import ValidationError

from services.verdict.engine import evaluate
from services.verdict.rules import VerdictSettings
from shared.schemas.ideas import EvidenceItem, Goal
from shared.schemas.verdict import Decision, Dimension, GateStatus, VerdictRequest


@pytest.mark.parametrize(
    ("goal", "expected"),
    [(Goal.STARTUP, 64.5), (Goal.PORTFOLIO, 70.5), (Goal.COURSE_PROJECT, 73.0)],
)
def test_goal_weights(
    request_data: VerdictRequest, rules: VerdictSettings, goal: Goal, expected: float
) -> None:
    request_data.profile.goal = goal
    verdict = evaluate(request_data, rules)
    assert verdict.score == expected
    assert verdict.confidence == 0.74
    assert verdict.verdict == (Decision.GO if expected >= 70 else Decision.PIVOT)
    assert set(verdict.gates.model_dump().values()) == {GateStatus.PASS}
    assert verdict.weakest_dimension == Dimension.COMPETITION
    assert verdict.stability is None


def test_evidence_gate_counts_independent_origins(
    request_data: VerdictRequest, rules: VerdictSettings
) -> None:
    request_data.evidence[2].independent_source_id = request_data.evidence[1].independent_source_id
    request_data.legal_or_safety_blocker = "Regulatory blocker"
    result = evaluate(request_data, rules)
    assert result.verdict == Decision.INSUFFICIENT_EVIDENCE
    assert result.gates.evidence == GateStatus.FAIL
    assert result.gates.risk == GateStatus.NOT_EVALUATED
    assert result.score is None
    assert "Found 2 sources on 2 platforms" in result.reason


def test_evidence_gate_requires_two_platforms(
    request_data: VerdictRequest, rules: VerdictSettings
) -> None:
    for item in request_data.evidence:
        item.source = "github"
    result = evaluate(request_data, rules)
    assert result.verdict == Decision.INSUFFICIENT_EVIDENCE
    assert "Found 3 sources on 1 platforms" in result.reason


def test_no_evidence_can_abstain(request_data: VerdictRequest, rules: VerdictSettings) -> None:
    data = request_data.model_dump()
    data.update(scores=[], evidence=[])
    result = evaluate(VerdictRequest.model_validate(data), rules)
    assert result.verdict == Decision.INSUFFICIENT_EVIDENCE
    assert result.gates.evidence == GateStatus.FAIL


def test_feasibility_gate_reports_hours_gap(
    request_data: VerdictRequest, rules: VerdictSettings
) -> None:
    request_data.estimated_build_hours = 241
    result = evaluate(request_data, rules)
    assert result.verdict == Decision.NO_GO
    assert result.gates.feasibility == GateStatus.FAIL
    assert result.gates.risk == GateStatus.NOT_EVALUATED
    assert result.score is None
    assert "Hours gap: 1." in result.reason


def test_feasibility_gate_passes_at_exact_capacity(
    request_data: VerdictRequest, rules: VerdictSettings
) -> None:
    request_data.estimated_build_hours = 240
    assert evaluate(request_data, rules).gates.feasibility == GateStatus.PASS


def test_risk_gate_names_blocker(request_data: VerdictRequest, rules: VerdictSettings) -> None:
    request_data.legal_or_safety_blocker = "Required data use is prohibited"
    result = evaluate(request_data, rules)
    assert result.verdict == Decision.NO_GO
    assert result.gates.risk == GateStatus.FAIL
    assert result.score is None
    assert request_data.legal_or_safety_blocker in result.reason


@pytest.mark.parametrize(("score", "expected"), [(2.999, GateStatus.FAIL), (3, GateStatus.PASS)])
def test_duplicate_gate_names_product_and_honors_boundary(
    request_data: VerdictRequest, rules: VerdictSettings, score: float, expected: GateStatus
) -> None:
    request_data.duplicate_product = "Existing Product"
    next(
        item for item in request_data.scores if item.dimension == Dimension.DIFFERENTIATION
    ).score = score
    result = evaluate(request_data, rules)
    assert result.gates.duplicate == expected
    if expected == GateStatus.FAIL:
        assert result.verdict == Decision.NO_GO
        assert result.score is None
        assert "Existing Product" in result.reason
    else:
        assert result.verdict == Decision.GO


@pytest.mark.parametrize("duplicate", [None, "Existing Product"])
def test_missing_evidence_backed_score(
    request_data: VerdictRequest, rules: VerdictSettings, duplicate: str | None
) -> None:
    request_data.duplicate_product = duplicate
    request_data.scores = [
        score for score in request_data.scores if score.dimension != Dimension.DIFFERENTIATION
    ]
    result = evaluate(request_data, rules)
    assert result.verdict == Decision.INSUFFICIENT_EVIDENCE
    assert result.score is None
    assert "differentiation" in result.reason


@pytest.mark.parametrize(
    ("score", "expected"),
    [
        (2.4999, Decision.NO_GO),
        (2.5, Decision.PIVOT),
        (3.4999, Decision.PIVOT),
        (3.5, Decision.GO),
    ],
)
def test_score_thresholds(
    request_data: VerdictRequest, rules: VerdictSettings, score: float, expected: Decision
) -> None:
    for item in request_data.scores:
        item.score = score
    assert evaluate(request_data, rules).verdict == expected


@pytest.mark.parametrize("dimension", list(Dimension))
def test_required_floors(
    request_data: VerdictRequest, rules: VerdictSettings, dimension: Dimension
) -> None:
    for score in request_data.scores:
        score.score = 1.49 if score.dimension == dimension else 5
    result = evaluate(request_data, rules)
    assert result.score is not None and result.score >= 70
    assert result.verdict == (Decision.GO if dimension == Dimension.LEARNING else Decision.PIVOT)
    assert result.weakest_dimension == dimension


def test_floor_edge_and_low_score_precedence(request_data: VerdictRequest) -> None:
    for score in request_data.scores:
        score.score = 1.5 if score.dimension == Dimension.RISK else 5
    assert evaluate(request_data, VerdictSettings()).verdict == Decision.GO
    assert evaluate(request_data, VerdictSettings(floor=1.51)).verdict == Decision.PIVOT
    for score in request_data.scores:
        score.score = 1
    assert evaluate(request_data, VerdictSettings()).verdict == Decision.NO_GO


@pytest.mark.parametrize(
    ("confidence", "expected"),
    [
        (0.4571428571428571, Decision.INSUFFICIENT_EVIDENCE),
        (0.4571428571428572, Decision.GO),
    ],
)
def test_default_confidence_boundary(
    request_data: VerdictRequest,
    rules: VerdictSettings,
    confidence: float,
    expected: Decision,
) -> None:
    for item in request_data.scores:
        item.confidence = confidence
    assert evaluate(request_data, rules).verdict == expected


def test_configured_confidence_boundary_is_inclusive(request_data: VerdictRequest) -> None:
    assert evaluate(request_data, VerdictSettings(confidence_threshold=0.74)).verdict == Decision.GO
    strict = VerdictSettings(confidence_threshold=0.740001)
    assert evaluate(request_data, strict).verdict == Decision.INSUFFICIENT_EVIDENCE


def test_source_confidence_caps_at_five(
    request_data: VerdictRequest, rules: VerdictSettings
) -> None:
    for number in range(3, 6):
        payload = request_data.evidence[0].model_dump()
        payload.update(
            evidence_id=f"extra_{number}#c0",
            card_id=f"extra_{number}",
            url=f"https://example.org/extra/{number}",
            independent_source_id=f"origin_extra_{number}",
        )
        request_data.evidence.append(EvidenceItem.model_validate(payload))
    assert evaluate(request_data, rules).confidence == 0.86


def test_output_is_deterministic_and_inputs_preserved(
    request_data: VerdictRequest, rules: VerdictSettings
) -> None:
    original = request_data.model_dump_json()
    first = evaluate(request_data, rules).model_dump_json()
    assert request_data.model_dump_json() == original
    request_data.evidence.reverse()
    request_data.scores.reverse()
    assert evaluate(request_data, rules).model_dump_json() == first


def test_settings_validate_weight_totals(rules: VerdictSettings) -> None:
    weights = {goal: preset.copy() for goal, preset in rules.weights.items()}
    weights[Goal.STARTUP][Dimension.COMPETITION] = 99
    with pytest.raises(ValidationError, match="sum to 100"):
        VerdictSettings(weights=weights)


def test_configuration_can_change_thresholds(
    request_data: VerdictRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("IDEAXIS_VERDICT_GO_THRESHOLD", "71")
    assert evaluate(request_data, VerdictSettings()).verdict == Decision.PIVOT
    with pytest.raises(ValidationError, match="T_no must be below"):
        VerdictSettings(no_threshold=71)
