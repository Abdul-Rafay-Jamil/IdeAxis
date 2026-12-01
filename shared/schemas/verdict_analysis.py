"""Opt-in M11 contracts. The default Verdict wire shape remains unchanged."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from shared.schemas.common import (
    CitationId,
    Contract,
    Identifier,
    Percentage,
    Probability,
    Score,
    Text,
    V1Contract,
)
from shared.schemas.verdict import Decision, Dimension, Gates, Verdict, VerdictRequest


class SensitivityScenario(Contract):
    kind: Literal["weight", "score"]
    direction: Literal["increase", "decrease"]
    dimension: Dimension
    original_value: Percentage
    adjusted_value: Percentage
    adjusted_weights: dict[Dimension, Percentage] | None = None
    adjusted_scores: dict[Dimension, Score] | None = None
    score: Percentage | None
    verdict: Decision
    gates: Gates
    changed: bool


class AnalyzedVerdict(Verdict):
    sensitivity_scenarios: list[SensitivityScenario]


class AcceptedObjection(Contract):
    objection_id: Identifier
    critic_review_id: Identifier
    disposition: Literal["accepted"]
    dimension: Dimension
    evidence_ids: Annotated[list[CitationId], Field(min_length=1, max_length=50)]
    reason: Text

    @model_validator(mode="after")
    def unique_citations(self) -> Self:
        if len(set(self.evidence_ids)) != len(self.evidence_ids):
            raise ValueError("objection citations must be unique")
        return self


class ChallengeRequest(V1Contract):
    baseline: VerdictRequest
    accepted_objections: Annotated[list[AcceptedObjection], Field(min_length=1, max_length=50)]

    @model_validator(mode="after")
    def check_objections(self) -> Self:
        dimensions = {score.dimension for score in self.baseline.scores}
        evidence = {item.evidence_id for item in self.baseline.evidence}
        seen: dict[str, AcceptedObjection] = {}
        for objection in self.accepted_objections:
            if objection.dimension not in dimensions:
                raise ValueError("an objection must target an existing score")
            if set(objection.evidence_ids) - evidence:
                raise ValueError("objection citations must resolve to submitted evidence")
            if seen.setdefault(objection.objection_id, objection) != objection:
                raise ValueError("conflicting objections cannot share an id")
        return self


class AppliedAdjustment(Contract):
    dimension: Dimension
    accepted_objections: list[AcceptedObjection]
    original_score: Score
    adjusted_score: Score
    original_confidence: Probability
    adjusted_confidence: Probability


class ChallengeResult(V1Contract):
    original: Verdict
    adjusted: AnalyzedVerdict
    adjustments: list[AppliedAdjustment]


class ScoreImprovement(Contract):
    dimension: Dimension
    original_score: Score
    proposed_score: Score
    increase: Score
    explanation: Text


class WhatIfBlocker(Contract):
    code: Literal[
        "evidence", "feasibility", "risk", "missing_scores", "confidence", "unreachable_score"
    ]
    explanation: Text


class WhatIfResult(V1Contract):
    current: Verdict
    target_score: Percentage
    changes: list[ScoreImprovement]
    projected: Verdict | None
    blockers: list[WhatIfBlocker]
    explanation: Text
