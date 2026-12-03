"""Apply already-reviewed objections to a copy of the scored inputs."""

from collections import defaultdict
from fractions import Fraction

from services.verdict.engine import evaluate, wire_value
from services.verdict.rules import VerdictSettings
from services.verdict.sensitivity import analyzed_verdict, summarize
from shared.schemas.verdict import Dimension
from shared.schemas.verdict_analysis import (
    AcceptedObjection,
    AppliedAdjustment,
    ChallengeRequest,
    ChallengeResult,
)


def apply_challenge(request: ChallengeRequest, settings: VerdictSettings) -> ChallengeResult:
    unique = {objection.objection_id: objection for objection in request.accepted_objections}
    by_dimension: dict[Dimension, list[AcceptedObjection]] = defaultdict(list)
    for objection_id in sorted(unique):
        objection = unique[objection_id]
        by_dimension[objection.dimension].append(objection)

    original = evaluate(request.baseline, settings)
    original, _ = summarize(request.baseline, settings, original)
    adjustments: list[AppliedAdjustment] = []
    scores = []
    for item in original.scores:
        objections = by_dimension.get(item.dimension)
        if not objections:
            scores.append(item)
            continue
        count = len(objections)
        score = wire_value(max(Fraction(0), Fraction(str(item.score)) - Fraction(min(count, 2), 2)))
        confidence = wire_value(
            max(Fraction(0), Fraction(str(item.confidence)) - Fraction(count, 10))
        )
        scores.append(item.model_copy(update={"score": score, "confidence": confidence}))
        adjustments.append(
            AppliedAdjustment(
                dimension=item.dimension,
                accepted_objections=objections,
                original_score=item.score,
                adjusted_score=score,
                original_confidence=item.confidence,
                adjusted_confidence=confidence,
            )
        )

    changed = request.baseline.model_copy(update={"scores": scores})
    adjusted, scenarios = summarize(changed, settings, evaluate(changed, settings))
    return ChallengeResult(
        original=original, adjusted=analyzed_verdict(adjusted, scenarios), adjustments=adjustments
    )
