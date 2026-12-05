"""Score, decision, and rule contracts shared across M9–M13."""

from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from shared.schemas.common import (
    CitationId,
    Contract,
    Count,
    Identifier,
    NonNegative,
    Percentage,
    PositiveInt,
    Probability,
    Score,
    ShortText,
    Text,
    V1Contract,
    VersionTag,
)
from shared.schemas.ideas import EvidenceItem, StudentProfile


class Dimension(StrEnum):
    DEMAND_PAIN = "demand_pain"
    COMPETITION = "competition"
    DIFFERENTIATION = "differentiation"
    FEASIBILITY = "feasibility"
    RISK = "risk"
    LEARNING = "learning"


class Decision(StrEnum):
    GO = "GO"
    PIVOT = "PIVOT"
    NO_GO = "NO-GO"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


class GateStatus(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    NOT_EVALUATED = "not_evaluated"


class Stability(StrEnum):
    STABLE = "STABLE"
    BORDERLINE = "BORDERLINE"


PROFILE_CONFIDENCE_CAP = 0.6  # a score resting on the profile alone is never confident


class DimensionScore(V1Contract):
    dimension: Dimension
    score: Score
    confidence: Probability
    # An evidence-based score cites at least one id. A profile-based feasibility score
    # (``basis == "profile"``, prompt v3) cites none and never counts toward the evidence gate.
    evidence_ids: list[CitationId]
    basis: Literal["evidence", "profile"] = "evidence"
    features: dict[Identifier, float]
    reason: Text
    rubric_version: VersionTag
    model: VersionTag

    @model_validator(mode="after")
    def check_citations(self) -> Self:
        if len(set(self.evidence_ids)) != len(self.evidence_ids):
            raise ValueError("score citations must be unique")
        if self.basis == "evidence":
            if not self.evidence_ids:
                raise ValueError("an evidence-based score must cite at least one evidence id")
        elif (
            self.dimension is not Dimension.FEASIBILITY
            or self.evidence_ids
            or self.confidence > PROFILE_CONFIDENCE_CAP
        ):
            raise ValueError(
                "only a feasibility score may rest on the profile; it cites no evidence id "
                f"and its confidence is at most {PROFILE_CONFIDENCE_CAP}"
            )
        return self


class Gates(Contract):
    evidence: GateStatus = GateStatus.NOT_EVALUATED
    feasibility: GateStatus = GateStatus.NOT_EVALUATED
    risk: GateStatus = GateStatus.NOT_EVALUATED
    duplicate: GateStatus = GateStatus.NOT_EVALUATED


class Thresholds(Contract):
    T_go: Percentage = 70.0
    T_no: Percentage = 50.0
    floor: Score = 1.5
    confidence: Probability = 0.5

    @model_validator(mode="after")
    def check_order(self) -> Self:
        if self.T_no >= self.T_go:
            raise ValueError("T_no must be below T_go")
        return self


class Versions(Contract):
    engine: VersionTag
    rubrics: VersionTag
    profile_weights: VersionTag


class WhatIf(Contract):
    change: Text
    new_score: Percentage
    new_verdict: Decision


class Sensitivity(Contract):
    runs: Count
    flipped: Count
    tipping_changes: list[Text]

    @model_validator(mode="after")
    def check_flips(self) -> Self:
        if self.flipped > self.runs:
            raise ValueError("flipped runs cannot exceed sensitivity runs")
        return self


class VerdictRequest(V1Contract):
    idea_id: Identifier
    version: PositiveInt
    run_id: Identifier
    profile: StudentProfile
    scores: Annotated[list[DimensionScore], Field(max_length=6)]
    evidence: list[EvidenceItem]
    estimated_build_hours: NonNegative
    legal_or_safety_blocker: ShortText | None = None
    duplicate_product: ShortText | None = None
    rubrics_version: VersionTag

    @model_validator(mode="after")
    def check_scores_and_evidence(self) -> Self:
        if len({score.dimension for score in self.scores}) != len(self.scores):
            raise ValueError("submit at most one score per dimension")
        citations = {item.evidence_id for item in self.evidence}
        if len(citations) != len(self.evidence):
            raise ValueError("evidence ids must be unique")
        if any(set(score.evidence_ids) - citations for score in self.scores):
            raise ValueError("score citations must resolve to submitted evidence")
        document_origins: dict[str, str] = {}
        origins: dict[str, str] = {}
        for item in self.evidence:
            document_url = str(item.url).partition("#")[0]
            origin = item.independent_source_id
            if document_origins.setdefault(document_url, origin) != origin:
                raise ValueError(
                    "the same document URL cannot represent multiple independent sources"
                )
            if origins.setdefault(origin, item.source) != item.source:
                raise ValueError("an independent source must have a single canonical platform")
        return self


class Verdict(V1Contract):
    idea_id: Identifier
    version: PositiveInt
    run_id: Identifier
    verdict: Decision
    stability: Stability | None = None
    score: Percentage | None = None
    confidence: Probability | None = None
    gates: Gates
    weights: dict[Dimension, Percentage]
    thresholds: Thresholds
    scores: Annotated[list[DimensionScore], Field(max_length=6)]
    weakest_dimension: Dimension | None = None
    reason: Text
    what_would_make_go: list[WhatIf] | None = None
    sensitivity: Sensitivity | None = None
    versions: Versions
