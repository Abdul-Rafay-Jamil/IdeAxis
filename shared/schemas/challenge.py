"""Public claim challenges and internal challenge storage contracts."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from shared.schemas.common import (
    CitationId,
    Contract,
    Identifier,
    PositiveInt,
    ShortText,
    V1Contract,
)
from shared.schemas.critic import EvaluationContext, ReviewResponse
from shared.schemas.runs import RunState
from shared.schemas.verdict import Dimension, Verdict
from shared.schemas.verdict_analysis import AppliedAdjustment


class ClaimChallenge(Contract):
    base_run_id: Identifier
    version: PositiveInt
    dimension: Dimension
    kind: Literal["recheck", "counterevidence"] = "recheck"
    evidence_ids: Annotated[list[CitationId], Field(max_length=6)] = []
    excerpt: ShortText | None = None

    @model_validator(mode="after")
    def check_counterevidence(self) -> Self:
        if self.kind == "counterevidence":
            if not self.excerpt or not self.evidence_ids:
                raise ValueError("counterevidence requires citation IDs and a literal excerpt")
        elif self.excerpt or self.evidence_ids:
            raise ValueError("recheck uses the score's existing citations")
        if len(set(self.evidence_ids)) != len(self.evidence_ids):
            raise ValueError("citation IDs must be unique")
        return self


class ChallengeSubmission(Contract):
    request: ClaimChallenge
    idempotency_key: Identifier | None = None


class ChallengeAccepted(V1Contract):
    run_id: Identifier
    status: RunState


class ChallengeResult(V1Contract):
    request: ClaimChallenge
    disposition: Literal["accepted", "rejected"]
    review: ReviewResponse
    rerun_dimensions: Annotated[list[Dimension], Field(max_length=6)] = []
    adjustments: Annotated[list[AppliedAdjustment], Field(max_length=6)] = []
    verdict: Verdict | None = None

    @model_validator(mode="after")
    def check_result(self) -> Self:
        if (self.verdict is not None) != (self.disposition == "accepted"):
            raise ValueError("only an accepted challenge may carry a revised verdict")
        return self


class FinishChallenge(Contract):
    result: ChallengeResult
    evaluation: EvaluationContext | None = None
