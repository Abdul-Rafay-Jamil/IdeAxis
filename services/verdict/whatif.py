"""Find a minimum total score increase, holding evidence and confidence fixed."""

from fractions import Fraction
from math import inf, nextafter

from services.verdict.engine import (
    DUPLICATE_SCORE_MINIMUM,
    GO_FLOOR_DIMENSIONS,
    MAX_SCORE,
    evaluate,
    weighted_score,
    wire_value,
)
from services.verdict.rules import VerdictSettings
from services.verdict.sensitivity import summarize
from shared.schemas.verdict import Decision, Dimension, GateStatus, Verdict, VerdictRequest
from shared.schemas.verdict_analysis import ScoreImprovement, WhatIfBlocker, WhatIfResult

RUBRIC_ACTIONS = {
    Dimension.DEMAND_PAIN: "Look for independent evidence of frequent, costly pain.",
    Dimension.COMPETITION: "Test whether a narrower customer segment has fewer direct substitutes.",
    Dimension.DIFFERENTIATION: "Compare the core features for the same users and document a gap.",
    Dimension.FEASIBILITY: "Reduce the project scope or prototype the hardest integration.",
    Dimension.RISK: "Investigate remaining privacy, safety and dependency risks.",
    Dimension.LEARNING: "Identify a deliverable that demonstrates a target skill.",
}


def _proposed_input(request: VerdictRequest, proposed: dict[Dimension, float]) -> VerdictRequest:
    return request.model_copy(
        update={
            "scores": [
                item.model_copy(update={"score": proposed[item.dimension]})
                for item in request.scores
            ]
        }
    )


def _blocker(result: Verdict) -> WhatIfBlocker:
    if result.gates.evidence == GateStatus.FAIL:
        return WhatIfBlocker(code="evidence", explanation=result.reason)
    if result.gates.feasibility == GateStatus.FAIL:
        return WhatIfBlocker(code="feasibility", explanation=result.reason)
    if result.gates.risk == GateStatus.FAIL:
        return WhatIfBlocker(code="risk", explanation=result.reason)
    if result.score is None:
        return WhatIfBlocker(code="missing_scores", explanation=result.reason)
    if result.verdict == Decision.INSUFFICIENT_EVIDENCE:
        return WhatIfBlocker(code="confidence", explanation=result.reason)
    return WhatIfBlocker(code="unreachable_score", explanation=result.reason)


def propose(
    request: VerdictRequest, settings: VerdictSettings, *, current: Verdict | None = None
) -> WhatIfResult:
    base = current
    if base is None:
        base, _ = summarize(request, settings, evaluate(request, settings))
    result = WhatIfResult(
        current=base,
        target_score=base.thresholds.T_go,
        changes=[],
        projected=None,
        blockers=[],
        explanation="Current verdict already meets the GO rules. See its stability separately.",
    )
    if base.verdict == Decision.GO:
        return result

    # With fixed non-score inputs, no score increase can help if even all fives fail.
    maximum = {item.dimension: float(MAX_SCORE) for item in base.scores}
    ceiling = evaluate(_proposed_input(request, maximum), settings)
    if ceiling.verdict != Decision.GO:
        result.blockers = [_blocker(ceiling)]
        result.explanation = "Resolve the reported blocker before proposing score changes."
        return result

    original = {item.dimension: item.score for item in base.scores}
    proposed = original.copy()
    for dimension in GO_FLOOR_DIMENSIONS:
        proposed[dimension] = max(proposed[dimension], base.thresholds.floor)
    if request.duplicate_product:
        dimension = Dimension.DIFFERENTIATION
        proposed[dimension] = max(proposed[dimension], float(DUPLICATE_SCORE_MINIMUM))

    # After required floors, each point buys weight/5. Take the largest gain first.
    weights = {dim: Fraction(settings.weights[request.profile.goal][dim]) for dim in Dimension}
    order = sorted(Dimension, key=lambda dim: -weights[dim])
    target = Fraction(str(result.target_score))
    for dimension in order:
        deficit = target - weighted_score(proposed, weights)
        if deficit <= 0 or not weights[dimension]:
            break
        amount = min(
            Fraction(MAX_SCORE),
            Fraction(str(proposed[dimension])) + deficit * MAX_SCORE / weights[dimension],
        )
        candidate = wire_value(amount)
        if Fraction(str(candidate)) < amount:
            candidate = nextafter(candidate, inf)
        proposed[dimension] = candidate

    hypothetical = _proposed_input(request, proposed)
    projected = evaluate(hypothetical, settings)
    if projected.verdict != Decision.GO:
        raise RuntimeError("the feasible score proposal did not reach GO")
    result.projected, _ = summarize(hypothetical, settings, projected)
    result.changes = [
        ScoreImprovement(
            dimension=dim,
            original_score=original[dim],
            proposed_score=proposed[dim],
            increase=wire_value(Fraction(str(proposed[dim])) - Fraction(str(original[dim]))),
            explanation=RUBRIC_ACTIONS[dim],
        )
        for dim in Dimension
        if proposed[dim] > original[dim]
    ]
    result.explanation = (
        "Meet the required minimums first, then improve the highest-weight dimensions. "
        "The projection holds evidence, confidence, and the other gate inputs fixed."
    )
    return result
