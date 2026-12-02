"""Re-evaluate each perturbation independently with the same decision engine."""

from collections.abc import Mapping
from fractions import Fraction
from typing import Literal

from services.verdict.engine import MAX_SCORE, evaluate, wire_value
from services.verdict.rules import VerdictSettings
from shared.schemas.verdict import (
    Decision,
    Dimension,
    Sensitivity,
    Stability,
    Verdict,
    VerdictRequest,
)
from shared.schemas.verdict_analysis import AnalyzedVerdict, SensitivityScenario

SHIFTS: tuple[tuple[int, Literal["increase", "decrease"]], ...] = (
    (1, "increase"),
    (-1, "decrease"),
)


def perturb_weight(
    weights: Mapping[Dimension, Fraction], dimension: Dimension, direction: int
) -> dict[Dimension, Fraction]:
    original = weights[dimension]
    adjusted = min(Fraction(100), original * (1 + Fraction(direction, 5)))
    others = 100 - original
    # A single 100% weight leaves no proportions. Split freed weight equally.
    return {
        dim: adjusted
        if dim == dimension
        else (100 - adjusted) * (weight / others if others else Fraction(1, len(weights) - 1))
        for dim, weight in weights.items()
    }


def summarize(
    request: VerdictRequest, settings: VerdictSettings, base: Verdict
) -> tuple[Verdict, list[SensitivityScenario]]:
    if base.score is None or base.verdict == Decision.INSUFFICIENT_EVIDENCE:
        return base, []

    scenarios: list[SensitivityScenario] = []
    weights = {dim: Fraction(settings.weights[request.profile.goal][dim]) for dim in Dimension}
    for dimension in Dimension:
        for shift, direction in SHIFTS:
            moved = perturb_weight(weights, dimension, shift)
            result = evaluate(request, settings, weights=moved)
            scenarios.append(
                SensitivityScenario(
                    kind="weight",
                    direction=direction,
                    dimension=dimension,
                    original_value=float(weights[dimension]),
                    adjusted_value=float(moved[dimension]),
                    adjusted_weights={dim: float(weight) for dim, weight in moved.items()},
                    score=result.score,
                    verdict=result.verdict,
                    gates=result.gates,
                    changed=result.verdict != base.verdict,
                )
            )

    # Base scores use enum order, so min also defines a stable confidence tie-break.
    least_confident = min(base.scores, key=lambda item: item.confidence)
    for shift, direction in SHIFTS:
        moved_score = wire_value(
            max(Fraction(0), min(Fraction(MAX_SCORE), Fraction(str(least_confident.score)) + shift))
        )
        scores = [
            item.model_copy(update={"score": moved_score})
            if item.dimension == least_confident.dimension
            else item
            for item in base.scores
        ]
        result = evaluate(request.model_copy(update={"scores": scores}), settings)
        scenarios.append(
            SensitivityScenario(
                kind="score",
                direction=direction,
                dimension=least_confident.dimension,
                original_value=least_confident.score,
                adjusted_value=moved_score,
                adjusted_scores={item.dimension: item.score for item in scores},
                score=result.score,
                verdict=result.verdict,
                gates=result.gates,
                changed=result.verdict != base.verdict,
            )
        )

    flips = [
        f"{item.dimension.value} {item.kind} {item.original_value:g} → "
        f"{item.adjusted_value:g}: {base.verdict} → {item.verdict}"
        for item in scenarios
        if item.changed
    ]
    summary = Sensitivity(runs=len(scenarios), flipped=len(flips), tipping_changes=flips)
    stability = Stability.BORDERLINE if flips else Stability.STABLE
    return base.model_copy(update={"sensitivity": summary, "stability": stability}), scenarios


def analyzed_verdict(base: Verdict, scenarios: list[SensitivityScenario]) -> AnalyzedVerdict:
    return AnalyzedVerdict.model_validate(base.model_dump() | {"sensitivity_scenarios": scenarios})
