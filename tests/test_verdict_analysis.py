from fractions import Fraction
from math import inf, nextafter

import pytest
from pydantic import ValidationError

from services.verdict.challenges import apply_challenge
from services.verdict.engine import evaluate
from services.verdict.rules import VerdictSettings
from services.verdict.sensitivity import perturb_weight, summarize
from services.verdict.whatif import propose
from shared.schemas.ideas import Goal
from shared.schemas.verdict import Decision, Dimension, GateStatus, Stability, VerdictRequest
from shared.schemas.verdict_analysis import AcceptedObjection, ChallengeRequest


def test_all_portfolio_perturbations(request_data: VerdictRequest, rules: VerdictSettings) -> None:
    original = request_data.model_dump_json()
    weights = {dim: Fraction(weight) for dim, weight in rules.weights[Goal.PORTFOLIO].items()}
    before = rules.model_dump()
    base = evaluate(request_data, rules)
    result, scenarios = summarize(request_data, rules, base)
    assert result.verdict == Decision.GO and result.score == 70.5
    assert result.stability == Stability.BORDERLINE
    assert result.sensitivity is not None and result.sensitivity.runs == 14
    assert result.sensitivity.flipped == sum(item.changed for item in scenarios)
    for index, dim in enumerate(Dimension):
        for offset, shift in enumerate((1, -1)):
            item = scenarios[2 * index + offset]
            moved = perturb_weight(weights, dim, shift)
            assert item.kind == "weight" and item.dimension == dim
            assert moved[dim] == weights[dim] * (1 + Fraction(shift, 5))
            assert item.adjusted_weights == {key: float(value) for key, value in moved.items()}
            assert sum(moved.values()) == 100 and min(moved.values()) >= 0
            assert all(
                moved[key] / weights[key] == (100 - moved[dim]) / (100 - weights[dim])
                for key in Dimension
                if key != dim
            )
            expected = evaluate(request_data, rules, weights=moved)
            assert (item.score, item.verdict) == (expected.score, expected.verdict)
    feasibility_down = scenarios[7]
    assert feasibility_down.adjusted_value == 20
    assert feasibility_down.score == pytest.approx(69.86666666666666)
    assert feasibility_down.verdict == Decision.PIVOT
    assert [(item.dimension, item.adjusted_value) for item in scenarios[-2:]] == [
        (Dimension.DEMAND_PAIN, 4.5),
        (Dimension.DEMAND_PAIN, 2.5),
    ]
    assert base.stability is None
    assert request_data.model_dump_json() == original and rules.model_dump() == before
    reversed_request = request_data.model_copy(update={"scores": request_data.scores[::-1]})
    assert summarize(reversed_request, rules, evaluate(reversed_request, rules)) == (
        result,
        scenarios,
    )


def test_degenerate_presets_stay_normalized() -> None:
    focused = {dim: Fraction(100 if dim == Dimension.DEMAND_PAIN else 0) for dim in Dimension}
    assert perturb_weight(focused, Dimension.DEMAND_PAIN, 1) == focused
    assert perturb_weight(focused, Dimension.COMPETITION, 1) == focused
    moved = perturb_weight(focused, Dimension.DEMAND_PAIN, -1)
    assert list(moved.values()) == [80, 4, 4, 4, 4, 4]
    assert sum(moved.values()) == 100


@pytest.mark.parametrize(("score", "up", "down"), [(4.8, 5, 3.8), (0.2, 1.2, 0)])
def test_least_confident_score_is_clipped(
    request_data: VerdictRequest, rules: VerdictSettings, score: float, up: float, down: float
) -> None:
    item = request_data.scores[1]
    item.confidence, item.score = 0.7, score
    base = evaluate(request_data, rules)
    _, scenarios = summarize(request_data, rules, base)
    assert [s.dimension for s in scenarios[-2:]] == [item.dimension, item.dimension]
    assert [s.adjusted_value for s in scenarios[-2:]] == [up, down]
    assert scenarios[-1].adjusted_scores is not None
    assert scenarios[-1].adjusted_scores[item.dimension] == down


def test_score_sensitivity_can_fail_duplicate_gate(
    request_data: VerdictRequest, rules: VerdictSettings
) -> None:
    request_data.duplicate_product = "same-user competitor"
    request_data.scores[2].confidence = 0.7
    result, scenarios = summarize(request_data, rules, evaluate(request_data, rules))
    assert result.stability == Stability.BORDERLINE
    assert scenarios[-1].dimension == Dimension.DIFFERENTIATION
    assert scenarios[-1].verdict == Decision.NO_GO
    assert scenarios[-1].gates.duplicate == GateStatus.FAIL
    assert scenarios[-1].score is None


@pytest.mark.parametrize("blocked_by", ["evidence", "missing_score", "confidence", "risk"])
def test_unscorable_or_abstaining_verdict_has_no_stability(
    request_data: VerdictRequest, rules: VerdictSettings, blocked_by: str
) -> None:
    if blocked_by == "evidence":
        request_data.evidence.clear()
    elif blocked_by == "missing_score":
        request_data.scores.pop()
    elif blocked_by == "confidence":
        for item in request_data.scores:
            item.confidence = 0.3
    else:
        request_data.legal_or_safety_blocker = "A legal blocker"
    base = evaluate(request_data, rules)
    assert summarize(request_data, rules, base) == (base, [])
    assert base.stability is None and base.sensitivity is None


def test_portfolio_competition_improvement_is_stable(
    request_data: VerdictRequest, rules: VerdictSettings
) -> None:
    request_data.scores[1].score = 3
    result, scenarios = summarize(request_data, rules, evaluate(request_data, rules))
    assert (result.verdict, result.score, result.stability) == (Decision.GO, 73.5, Stability.STABLE)
    assert scenarios[7].score == pytest.approx(73.06666666666666)
    assert all(not scenario.changed for scenario in scenarios)


def objection(index: int, dimension: Dimension = Dimension.FEASIBILITY) -> AcceptedObjection:
    return AcceptedObjection(
        objection_id=f"objection_{index}",
        critic_review_id="review_1",
        disposition="accepted",
        dimension=dimension,
        evidence_ids=["card_0#c0"],
        reason="Synthetic critic finding.",
    )


def test_accepted_objection_recalculates_actual_verdict(
    request_data: VerdictRequest, rules: VerdictSettings
) -> None:
    request = ChallengeRequest(baseline=request_data, accepted_objections=[objection(1)])
    before = request.model_dump_json()
    result = apply_challenge(request, rules)
    (adjustment,) = result.adjustments
    assert (adjustment.original_score, adjustment.adjusted_score) == (4, 3.5)
    assert (adjustment.original_confidence, adjustment.adjusted_confidence) == (0.8, 0.7)
    assert result.original.verdict == Decision.GO and result.original.score == 70.5
    assert result.adjusted.verdict == Decision.PIVOT and result.adjusted.score == 68
    assert result.adjusted.confidence == pytest.approx(0.7283333333333333)
    assert request.model_dump_json() == before


def test_challenge_deduplicates_caps_score_and_reduces_each_confidence(
    request_data: VerdictRequest, rules: VerdictSettings
) -> None:
    request_data.scores[1].score = 0.25
    request_data.scores[1].confidence = 0.05
    same = objection(1)
    objections = [objection(3), same, objection(4, Dimension.COMPETITION), objection(2), same]
    request = ChallengeRequest(baseline=request_data, accepted_objections=objections)
    result = apply_challenge(request, rules)
    competition, feasibility = result.adjustments
    assert (competition.adjusted_score, competition.adjusted_confidence) == (0, 0)
    assert (feasibility.adjusted_score, feasibility.adjusted_confidence) == (3, 0.5)
    assert [entry.objection_id for entry in feasibility.accepted_objections] == [
        "objection_1",
        "objection_2",
        "objection_3",
    ]
    assert result == apply_challenge(
        request.model_copy(update={"accepted_objections": objections[::-1]}), rules
    )


def test_challenge_can_trigger_duplicate_gate(
    request_data: VerdictRequest, rules: VerdictSettings
) -> None:
    request_data.duplicate_product = "Same customer and features"
    result = apply_challenge(
        ChallengeRequest(
            baseline=request_data,
            accepted_objections=[objection(1, Dimension.DIFFERENTIATION)],
        ),
        rules,
    )
    assert result.original.verdict == Decision.GO
    assert result.adjusted.verdict == Decision.NO_GO
    assert result.adjusted.gates.duplicate == GateStatus.FAIL
    assert result.adjusted.stability is None


def test_challenge_can_drop_overall_confidence_below_boundary(
    request_data: VerdictRequest, rules: VerdictSettings
) -> None:
    for item in request_data.scores:
        item.confidence = 0.46
    result = apply_challenge(
        ChallengeRequest(baseline=request_data, accepted_objections=[objection(1)]), rules
    )
    assert result.original.verdict == Decision.GO
    assert result.adjusted.verdict == Decision.INSUFFICIENT_EVIDENCE
    assert result.adjusted.confidence is not None and result.adjusted.confidence < 0.5
    assert result.adjusted.stability is None


@pytest.mark.parametrize("defect", ["unsupported", "unknown_citation", "conflicting_id", "absent"])
def test_challenge_rejects_unverified_structure(request_data: VerdictRequest, defect: str) -> None:
    entry = objection(1)
    payload = entry.model_dump()
    entries = [payload]
    if defect == "unsupported":
        payload["disposition"] = "unsupported"
    elif defect == "unknown_citation":
        payload["evidence_ids"] = ["other#c0"]
    elif defect == "conflicting_id":
        entries.append(payload | {"reason": "Different claim"})
    else:
        request_data.scores = [
            item for item in request_data.scores if item.dimension != entry.dimension
        ]
    with pytest.raises(ValidationError):
        ChallengeRequest.model_validate({"baseline": request_data, "accepted_objections": entries})


def test_whatif_already_go(request_data: VerdictRequest, rules: VerdictSettings) -> None:
    result = propose(request_data, rules)
    assert result.current.stability == Stability.BORDERLINE
    assert result.current.verdict == Decision.GO
    assert not result.changes and not result.blockers and result.projected is None


@pytest.mark.parametrize(("initial", "decision"), [(3.4, Decision.PIVOT), (2, Decision.NO_GO)])
def test_whatif_reaches_go_with_minimum_gain_and_no_mutation(
    request_data: VerdictRequest, rules: VerdictSettings, initial: float, decision: Decision
) -> None:
    for item in request_data.scores:
        item.score = initial
    before = request_data.model_dump_json()
    result = propose(request_data, rules)
    assert result.current.verdict == decision
    assert not result.blockers and result.projected is not None
    assert result.projected.verdict == Decision.GO and result.projected.score == 70
    assert result.changes[0 if initial == 3.4 else 1].dimension == Dimension.FEASIBILITY
    if initial == 3.4:
        assert len(result.changes) == 1 and result.changes[0].proposed_score == 3.8
    else:
        assert {change.dimension: change.proposed_score for change in result.changes} == {
            Dimension.FEASIBILITY: 5,
            Dimension.LEARNING: 5,
            Dimension.DEMAND_PAIN: 3,
        }
    assert request_data.model_dump_json() == before
    assert result.projected.confidence == result.current.confidence


@pytest.mark.parametrize(
    "code", ["risk", "feasibility", "evidence", "confidence", "missing_scores"]
)
def test_whatif_reports_non_score_blockers(
    request_data: VerdictRequest, rules: VerdictSettings, code: str
) -> None:
    if code == "risk":
        request_data.legal_or_safety_blocker = "Prohibited data"
    elif code == "feasibility":
        request_data.estimated_build_hours = 241
    elif code == "confidence":
        for item in request_data.scores:
            item.confidence = 0
    elif code == "missing_scores":
        request_data.scores.pop()
    else:
        request_data.evidence.pop()
    result = propose(request_data, rules)
    assert [blocker.code for blocker in result.blockers] == [code]
    assert result.projected is None and not result.changes


def test_whatif_applies_only_relevant_floors_and_duplicate_exception(
    request_data: VerdictRequest, rules: VerdictSettings
) -> None:
    for item in request_data.scores:
        item.score = 5
    request_data.scores[1].score = 1
    request_data.scores[2].score = 2.9
    request_data.scores[-1].score = 0
    request_data.duplicate_product = "Similar competitor"
    rules.go_threshold = 60
    result = propose(request_data, rules)
    assert result.current.gates.duplicate == GateStatus.FAIL
    assert {item.dimension: item.proposed_score for item in result.changes} == {
        Dimension.COMPETITION: 1.5,
        Dimension.DIFFERENTIATION: 3,
    }
    assert result.projected is not None and result.projected.verdict == Decision.GO
    assert result.projected.gates.duplicate == GateStatus.PASS


def test_whatif_keeps_threshold_and_optimal_tie_break_at_float_boundary(
    request_data: VerdictRequest, rules: VerdictSettings
) -> None:
    for item in request_data.scores:
        item.score = 5
    request_data.scores[0].score = nextafter(5, -inf)
    request_data.scores[1].score = nextafter(5, -inf)
    rules.go_threshold = 100
    result = propose(request_data, rules)
    assert result.current.score == nextafter(100, -inf)
    assert [item.dimension for item in result.changes] == [
        Dimension.DEMAND_PAIN,
        Dimension.COMPETITION,
    ]
    assert all(item.proposed_score == 5 for item in result.changes)
    assert result.projected is not None and result.projected.score == 100


def test_whatif_equal_top_weights_choose_schema_order(
    request_data: VerdictRequest, rules: VerdictSettings
) -> None:
    weights = {goal: preset.copy() for goal, preset in rules.weights.items()}
    weights[Goal.PORTFOLIO] = dict(zip(Dimension, [20, 20, 15, 20, 10, 15], strict=True))
    settings = VerdictSettings(weights=weights)
    for item in request_data.scores:
        item.score = 3.4
    proposal = propose(request_data, settings)
    (change,) = proposal.changes
    assert (change.dimension, change.proposed_score) == (Dimension.DEMAND_PAIN, 3.9)


def test_whatif_rounds_proposal_up_only_to_a_replayable_threshold(
    request_data: VerdictRequest, rules: VerdictSettings
) -> None:
    weights = {goal: preset.copy() for goal, preset in rules.weights.items()}
    weights[Goal.PORTFOLIO] = dict(zip(Dimension, [33, 15, 15, 15, 10, 12], strict=True))
    settings = VerdictSettings(weights=weights)
    for item in request_data.scores:
        item.score = 3.4
    proposal = propose(request_data, settings)
    (change,) = proposal.changes
    assert proposal.projected is not None and proposal.projected.verdict == Decision.GO
    request_data.scores[0].score = nextafter(change.proposed_score, -inf)
    assert evaluate(request_data, settings).verdict == Decision.PIVOT
