"""Typed ports between M3 and the evidence (M5/M6) and scoring (M9/M10) modules."""

from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, Field, model_validator

from shared.schemas.common import (
    CitationId,
    Contract,
    Count,
    Identifier,
    NonNegative,
    PositiveInt,
    ShortText,
    Text,
    V1Contract,
    VersionTag,
)
from shared.schemas.ideas import EvidenceItem, StudentProfile
from shared.schemas.inference import ScoringUsage
from shared.schemas.runs import DownstreamAttempt
from shared.schemas.verdict import Dimension, DimensionScore

EvidenceMode = Literal["mock", "live"]


class EvidenceQuery(V1Contract):
    run_id: Identifier
    idea_id: Identifier
    version: PositiveInt
    idea_text: Text
    profile: StudentProfile
    page_limit: Count | None = None
    max_items: Annotated[int, Field(strict=True, gt=0, le=50)] = 12


class EvidenceResult(V1Contract):
    provider: VersionTag
    mode: EvidenceMode
    retrieved_at: AwareDatetime
    items: list[EvidenceItem]
    pages: Count | None = None
    embedding_model: VersionTag | None = None
    downstream: list[DownstreamAttempt] = []


class ScoringRequest(V1Contract):
    run_id: Identifier
    idea_id: Identifier
    version: PositiveInt
    idea_text: Text
    profile: StudentProfile
    evidence: list[EvidenceItem]
    agent: Identifier
    dimensions: Annotated[list[Dimension], Field(min_length=1)]
    rubrics_version: VersionTag
    completion_tokens_per_attempt: Annotated[int, Field(strict=True, ge=1, le=2048)] | None = None
    input_tokens_per_attempt: Annotated[int, Field(strict=True, ge=1, le=65536)] | None = None
    local_only: bool = False
    selective: bool = False


class Abstention(Contract):
    dimension: Dimension
    reason: Text


class ScoringResponse(V1Contract):
    """Cited scores or explicit abstentions. Optional signals are trusted M3 inputs."""

    agent: Identifier
    scores: list[DimensionScore]
    abstentions: list[Abstention] = []
    estimated_build_hours: NonNegative | None = None
    legal_or_safety_blocker: ShortText | None = None
    duplicate_product: ShortText | None = None
    # Added in Batch 5A (additive, schema_version stays 1): accounting from real M9 agents.
    usage: ScoringUsage | None = None
    blocked_evidence_ids: Annotated[list[CitationId], Field(max_length=100)] | None = None

    @model_validator(mode="after")
    def check_unique_dimensions(self) -> Self:
        seen = [score.dimension for score in self.scores]
        seen += [item.dimension for item in self.abstentions]
        if len(set(seen)) != len(seen):
            raise ValueError("each dimension must be scored or abstained exactly once")
        return self


class ScoredInputs(V1Contract):
    """Cacheable evidence and scorer output that feed M11 for one idea version."""

    evidence_provider: VersionTag
    evidence_mode: EvidenceMode
    evidence: list[EvidenceItem]
    scores: Annotated[list[DimensionScore], Field(max_length=6)]
    estimated_build_hours: NonNegative
    legal_or_safety_blocker: ShortText | None = None
    duplicate_product: ShortText | None = None
