"""Versioned M12 review contracts and immutable evaluation context."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from shared.schemas.common import CitationId, Contract, Identifier, ShortText, Text, V1Contract
from shared.schemas.ideas import EvidenceItem
from shared.schemas.verdict import Dimension, VerdictRequest
from shared.schemas.verdict_analysis import AcceptedObjection, ChallengeRequest

ReviewKind = Literal["claim", "recheck", "counterevidence", "competition", "saturation", "debate"]
Disposition = Literal["supported", "unverified", "unsupported", "accepted", "rejected", "rerun"]
Citations = Annotated[list[CitationId], Field(max_length=12)]


class ReviewItem(Contract):
    item_id: Identifier
    kind: ReviewKind
    dimension: Dimension
    text: Text
    evidence_ids: Citations = []
    excerpt: ShortText | None = None


class ReviewRequest(V1Contract):
    run_id: Identifier
    idea_id: Identifier
    idea_text: Text
    items: Annotated[list[ReviewItem], Field(min_length=1, max_length=30)]
    # Historical bytes let M12 detect evidence drift without trusting them as live evidence.
    snapshot: Annotated[list[EvidenceItem], Field(max_length=60)] = []

    @model_validator(mode="after")
    def check_bounds(self) -> Self:
        if len({item.item_id for item in self.items}) != len(self.items):
            raise ValueError("review item IDs must be unique")
        if len({key for item in self.items for key in item.evidence_ids}) > 60:
            raise ValueError("review exceeds the M6 batch citation limit")
        return self


class ReviewFinding(Contract):
    item_id: Identifier
    dimension: Dimension
    disposition: Disposition
    reason: Text
    evidence_ids: Citations = []


class ReviewResponse(V1Contract):
    run_id: Identifier
    idea_id: Identifier
    review_id: Identifier
    findings: Annotated[list[ReviewFinding], Field(min_length=1, max_length=30)]
    evidence: Annotated[list[EvidenceItem], Field(max_length=60)] = []


class EvaluationContext(Contract):
    """Reviewed scorer inputs before any M11 penalty. This record is internal to M2/M3."""

    baseline: VerdictRequest
    accepted: Annotated[list[AcceptedObjection], Field(max_length=50)] = []
    reviews: Annotated[list[ReviewResponse], Field(max_length=3)] = []

    @model_validator(mode="after")
    def check_integrity(self) -> Self:
        if len(self.baseline.evidence) > 60 or any(
            (item.run_id, item.idea_id) != (self.baseline.run_id, self.baseline.idea_id)
            for item in self.reviews
        ):
            raise ValueError("evaluation evidence or review identity is invalid")
        if len({item.objection_id for item in self.accepted}) != len(self.accepted):
            raise ValueError("the active objection ledger must contain unique IDs")
        if self.accepted:
            ChallengeRequest(baseline=self.baseline, accepted_objections=self.accepted)
        return self
