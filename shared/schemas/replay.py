"""Private v1 replay format. The only free-form content is replaced by typed values."""

import json
from hashlib import sha256
from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, Field, StringConstraints, model_validator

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
    V1Contract,
    VersionTag,
)
from shared.schemas.ideas import Goal
from shared.schemas.runs import TraceCache, TraceModule, TraceOutcome
from shared.schemas.verdict import (
    Decision,
    Dimension,
    Gates,
    Stability,
    Thresholds,
    Verdict,
    VerdictRequest,
)

MAX_REPLAY_BYTES = 65_536
REPLAY_ENGINE: Literal["m11@v1"] = "m11@v1"
Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
ReplayState = Literal["ready", "incomplete", "unsupported", "expired"]
ReplaySource = Literal["recorded", "synthetic"]


class ReplayEvidence(Contract):
    evidence_id: CitationId
    source: Identifier
    origin: Identifier
    document_sha256: Digest
    retrieved_at: AwareDatetime


class ReplayScore(Contract):
    dimension: Dimension
    score: Score
    confidence: Probability
    evidence_ids: Annotated[list[CitationId], Field(min_length=1, max_length=50)]
    model: VersionTag
    rubric_version: VersionTag


class ReplayInputs(Contract):
    goal: Goal
    hours_per_week: Annotated[NonNegative, Field(le=168)]
    weeks_available: PositiveInt
    team_size: PositiveInt
    estimated_build_hours: NonNegative
    blocker: bool
    duplicate: bool
    evidence: Annotated[list[ReplayEvidence], Field(max_length=50)]
    scores: Annotated[list[ReplayScore], Field(max_length=6)]
    rubrics_version: VersionTag

    @model_validator(mode="after")
    def check_citations(self) -> Self:
        ids = {item.evidence_id for item in self.evidence}
        if len(ids) != len(self.evidence):
            raise ValueError("duplicate replay evidence IDs")
        if len({item.dimension for item in self.scores}) != len(self.scores):
            raise ValueError("duplicate replay scores")
        for item in self.scores:
            citations = set(item.evidence_ids)
            if len(citations) != len(item.evidence_ids) or not citations <= ids:
                raise ValueError("invalid replay score citations")
        return self

    @classmethod
    def from_request(cls, request: VerdictRequest) -> Self:
        return cls(
            goal=request.profile.goal,
            hours_per_week=request.profile.hours_per_week,
            weeks_available=request.profile.weeks_available,
            team_size=request.profile.team_size,
            estimated_build_hours=request.estimated_build_hours,
            blocker=request.legal_or_safety_blocker is not None,
            duplicate=request.duplicate_product is not None,
            rubrics_version=request.rubrics_version,
            evidence=[
                ReplayEvidence(
                    evidence_id=item.evidence_id,
                    source=item.source,
                    origin=item.independent_source_id,
                    retrieved_at=item.retrieved_at,
                    document_sha256=sha256(str(item.url).partition("#")[0].encode()).hexdigest(),
                )
                for item in request.evidence
            ],
            scores=[
                ReplayScore(
                    dimension=item.dimension,
                    score=item.score,
                    confidence=item.confidence,
                    evidence_ids=item.evidence_ids,
                    model=item.model,
                    rubric_version=item.rubric_version,
                )
                for item in request.scores
            ],
        )


class ReplayRules(V1Contract):
    engine: Literal["m11@v1"] = REPLAY_ENGINE
    weights_version: VersionTag
    thresholds: Thresholds
    weights: dict[Dimension, Count]

    @model_validator(mode="after")
    def check_weights(self) -> Self:
        if set(self.weights) != set(Dimension) or sum(self.weights.values()) != 100:
            raise ValueError("replay requires all six weights, summing to 100")
        return self

    @classmethod
    def from_verdict(cls, verdict: Verdict) -> Self:
        if verdict.versions.engine != REPLAY_ENGINE or not all(
            weight.is_integer() for weight in verdict.weights.values()
        ):
            raise ValueError("unsupported verdict configuration")
        return cls(
            weights_version=verdict.versions.profile_weights,
            thresholds=verdict.thresholds,
            weights={dim: int(weight) for dim, weight in verdict.weights.items()},
        )


class ReplayDecision(Contract):
    decision: Decision
    score: Percentage | None
    confidence: Probability | None
    gates: Gates
    stability: Stability | None
    sensitivity_runs: Count | None
    sensitivity_flips: Count | None

    @classmethod
    def from_verdict(cls, verdict: Verdict) -> Self:
        sensitivity = verdict.sensitivity
        return cls(
            decision=verdict.verdict,
            score=verdict.score,
            confidence=verdict.confidence,
            gates=verdict.gates,
            stability=verdict.stability,
            sensitivity_runs=sensitivity.runs if sensitivity else None,
            sensitivity_flips=sensitivity.flipped if sensitivity else None,
        )


class ReplayObservation(Contract):
    step_id: PositiveInt
    parent_step: PositiveInt | None
    module: TraceModule | None
    operation: Identifier | None
    outcome: TraceOutcome | None
    cache_status: TraceCache | None
    attempt: PositiveInt | None
    retries: Count
    model: VersionTag | None
    prompt_version: VersionTag | None
    config_version: VersionTag | None
    tokens_in: Count | None
    tokens_out: Count | None
    calls: Count | None
    pages: Count | None
    steps: Count | None
    model_calls: Count | None
    fallbacks: Count | None
    cost_usd: NonNegative | None
    fallback_used: bool | None
    usage_incomplete: bool


class ReplayRecord(V1Contract):
    source: ReplaySource
    original_evidence_mode: Literal["mock", "live"]
    run_id: Identifier
    recorded_at: AwareDatetime
    expires_at: AwareDatetime | None
    inputs: ReplayInputs
    rules: ReplayRules
    original: ReplayDecision
    observations: Annotated[list[ReplayObservation], Field(max_length=256)]

    @model_validator(mode="after")
    def check_retention(self) -> Self:
        if self.source == "recorded" and (
            not self.expires_at or self.expires_at <= self.recorded_at
        ):
            raise ValueError("recorded replays require a valid expiry")
        if self.source == "synthetic" and self.expires_at is not None:
            raise ValueError("synthetic replays do not have a retention deadline")
        if self.source == "recorded" and (
            not self.observations
            or self.observations[0].operation != "validate_started"
            or self.observations[-1].operation != "validate_finished"
            or self.observations[-1].outcome != TraceOutcome.SUCCEEDED
            or not any(
                step.operation == "compute_verdict" and step.outcome == TraceOutcome.SUCCEEDED
                for step in self.observations
            )
        ):
            raise ValueError("incomplete recorded execution")
        seen: set[int] = set()
        for step in self.observations:
            if step.step_id in seen or (
                step.parent_step is not None and step.parent_step not in seen
            ):
                raise ValueError("invalid replay step ordering")
            seen.add(step.step_id)
        return self


class ReplayBundle(V1Contract):
    record: ReplayRecord
    integrity_sha256: Digest

    @classmethod
    def seal(cls, record: ReplayRecord) -> Self:
        return cls(record=record, integrity_sha256=record_digest(record))

    @model_validator(mode="after")
    def check_integrity(self) -> Self:
        if self.integrity_sha256 != record_digest(self.record):
            raise ValueError("replay integrity mismatch")
        return self


def record_digest(record: ReplayRecord) -> str:
    canonical = json.dumps(
        record.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode()
    return sha256(canonical).hexdigest()


class ReplayAvailability(V1Contract):
    run_id: Identifier
    state: ReplayState
    expires_at: AwareDatetime | None = None


class ReplayResult(V1Contract):
    kind: Literal["offline_replay"] = "offline_replay"
    source: ReplaySource
    original_evidence_mode: Literal["mock", "live"]
    run_id: Identifier
    integrity_sha256: Digest
    engine: VersionTag
    original_rules: ReplayRules
    original: ReplayDecision
    reproduced: ReplayDecision
    candidate_rules: ReplayRules | None = None
    candidate: ReplayDecision | None = None
