"""Discover request and result contracts."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from shared.schemas.analysis import AnalysisResponse
from shared.schemas.common import CitationId, Contract, Identifier, V1Contract
from shared.schemas.ideas import EvidenceItem
from shared.schemas.ideation import IdeationResponse
from shared.schemas.runs import RankedIdea, RunState


class DiscoverRequest(Contract):
    niche: Identifier | None = None
    max_ideas: Annotated[int, Field(strict=True, ge=1, le=4)] = 2


class DiscoverAccepted(V1Contract):
    run_id: Identifier
    status: RunState


DebateEvidence = Annotated[list[EvidenceItem], Field(max_length=60)]
CandidateEvidence = Annotated[list[EvidenceItem], Field(max_length=12)]


class DiscoveryResult(V1Contract):
    outcome: Literal["ranked", "insufficient_evidence", "all_defeated", "no_ideas"]
    analysis: AnalysisResponse
    debate: IdeationResponse | None = None
    evidence: DebateEvidence = []
    ranked_ideas: Annotated[list[RankedIdea], Field(max_length=4)] = []
    validation_evidence: dict[Identifier, CandidateEvidence] = {}

    @model_validator(mode="after")
    def check_ranked_ideas(self) -> Self:
        survivors = (
            {item.idea.idea_id: item.idea for item in self.debate.survivors} if self.debate else {}
        )
        ranked = {item.idea_id for item in self.ranked_ideas}
        if (
            len(ranked) != len(self.ranked_ideas)
            or {item.debate_idea_id for item in self.ranked_ideas} != set(survivors)
            or len(ranked) != len(survivors)
            or set(self.validation_evidence) != ranked
            or bool(ranked) != (self.outcome == "ranked")
        ):
            raise ValueError("Discover results must match the surviving ideas and their evidence")
        for item in self.ranked_ideas:
            draft = survivors.get(item.debate_idea_id or "")
            evidence = {entry.evidence_id for entry in self.validation_evidence[item.idea_id]}
            if (
                draft is None
                or item.title != draft.title
                or item.verdict.idea_id != item.idea_id
                or item.verdict.version != 1
                or any(set(score.evidence_ids) - evidence for score in item.verdict.scores)
            ):
                raise ValueError("Discover verdict identity or evidence does not match its idea")
        return self


class DiscoverSubmission(Contract):
    request: DiscoverRequest
    idempotency_key: Identifier | None = None


class DiscoveryApproval(Contract):
    approve: bool = Field(strict=True)


class EvidenceBatchRequest(Contract):
    ids: Annotated[list[CitationId], Field(min_length=1, max_length=60)]


class EvidenceBatch(V1Contract):
    items: Annotated[list[EvidenceItem], Field(max_length=60)]
