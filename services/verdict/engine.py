"""Pure deterministic verdict calculation for evidence and scorer outputs."""

from collections.abc import Mapping
from fractions import Fraction
from math import nextafter

from services.verdict.rules import VerdictSettings, decimal
from shared.schemas.verdict import (
    Decision,
    Dimension,
    Gates,
    GateStatus,
    Verdict,
    VerdictRequest,
    Versions,
)

GO_FLOOR_DIMENSIONS: tuple[Dimension, ...] = tuple(
    dim for dim in Dimension if dim != Dimension.LEARNING
)
DUPLICATE_SCORE_MINIMUM = 3
MAX_SCORE = 5


def wire_value(value: Fraction) -> float:
    """Preserve inclusive threshold comparisons when emitting a JSON number."""
    nearest = float(value)
    if Fraction(str(nearest)) > value:
        return nextafter(nearest, -float("inf"))
    return nearest


def evaluate(
    request: VerdictRequest,
    settings: VerdictSettings,
    *,
    weights: Mapping[Dimension, Fraction] | None = None,
) -> Verdict:
    scores_by_dimension = {score.dimension: score for score in request.scores}
    scores = [scores_by_dimension[dim] for dim in Dimension if dim in scores_by_dimension]
    thresholds = settings.thresholds
    if weights is None:
        weights = {
            dim: Fraction(weight) for dim, weight in settings.weights[request.profile.goal].items()
        }
    origins = {item.independent_source_id: item.source for item in request.evidence}
    gates = Gates()
    verdict = Verdict(
        idea_id=request.idea_id,
        version=request.version,
        run_id=request.run_id,
        verdict=Decision.INSUFFICIENT_EVIDENCE,
        gates=gates,
        weights={dim: float(weights[dim]) for dim in Dimension},
        thresholds=thresholds,
        scores=scores,
        reason="Insufficient evidence to reach a decision.",
        versions=Versions(
            engine="m11@v1",
            rubrics=request.rubrics_version,
            profile_weights=settings.weights_version,
        ),
    )

    platform_count = len(set(origins.values()))
    if len(origins) < 3 or platform_count < 2:
        gates.evidence = GateStatus.FAIL
        verdict.reason = (
            f"Need at least 3 independent sources on 2 platforms. "
            f"Found {len(origins)} sources on {platform_count} platforms."
        )
        return verdict
    gates.evidence = GateStatus.PASS

    profile = request.profile
    available_hours = decimal(profile.hours_per_week) * profile.weeks_available * profile.team_size
    hours_gap = decimal(request.estimated_build_hours) - available_hours
    if hours_gap > 0:
        gates.feasibility = GateStatus.FAIL
        verdict.verdict = Decision.NO_GO
        verdict.reason = (
            f"Estimated build effort exceeds available hours. Hours gap: {hours_gap:g}."
        )
        return verdict
    gates.feasibility = GateStatus.PASS

    if request.legal_or_safety_blocker:
        gates.risk = GateStatus.FAIL
        verdict.verdict = Decision.NO_GO
        verdict.reason = f"Legal or safety blocker: {request.legal_or_safety_blocker}"
        return verdict
    gates.risk = GateStatus.PASS

    differentiation = scores_by_dimension.get(Dimension.DIFFERENTIATION)
    if request.duplicate_product:
        if differentiation is None:
            verdict.reason = "A differentiation score is required to assess the duplicate gate."
            return verdict
        if differentiation.score < DUPLICATE_SCORE_MINIMUM:
            gates.duplicate = GateStatus.FAIL
            verdict.verdict = Decision.NO_GO
            verdict.reason = (
                "Existing product with the same user and core features: "
                f"{request.duplicate_product}"
            )
            return verdict
    gates.duplicate = GateStatus.PASS

    missing = [dimension.value for dimension in Dimension if dimension not in scores_by_dimension]
    if missing:
        verdict.reason = f"Missing evidence-backed scores for {', '.join(missing)}."
        return verdict

    weighted_total = weighted_score({item.dimension: item.score for item in scores}, weights)
    mean_confidence = sum((Fraction(str(score.confidence)) for score in scores), Fraction(0)) / 6
    confidence = Fraction(7, 10) * mean_confidence + Fraction(3, 50) * min(len(origins), 5)
    verdict.score = wire_value(weighted_total)
    verdict.confidence = wire_value(confidence)
    verdict.weakest_dimension = min(scores, key=lambda score: score.score).dimension

    if verdict.confidence < thresholds.confidence:
        verdict.reason = f"Overall confidence is below {thresholds.confidence}."
        return verdict

    floor_breaches = [
        score.dimension.value
        for score in scores
        if score.dimension in GO_FLOOR_DIMENSIONS and score.score < thresholds.floor
    ]
    if verdict.score >= thresholds.T_go and not floor_breaches:
        verdict.verdict = Decision.GO
        verdict.reason = "Score meets the GO threshold and all required floors."
    elif verdict.score >= thresholds.T_no:
        verdict.verdict = Decision.PIVOT
        verdict.reason = f"Weakest dimension: {verdict.weakest_dimension.value}."
        if floor_breaches:
            verdict.reason += f" Below floor: {', '.join(floor_breaches)}."
    else:
        verdict.verdict = Decision.NO_GO
        verdict.reason = "Score is below the NO-GO threshold."
    return verdict


def weighted_score(
    scores: Mapping[Dimension, float], weights: Mapping[Dimension, Fraction]
) -> Fraction:
    return (
        sum((Fraction(str(scores[dim])) * weights[dim] for dim in Dimension), Fraction(0))
        / MAX_SCORE
    )
