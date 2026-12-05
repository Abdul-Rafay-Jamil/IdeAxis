"""M8 idea generation and debate contracts (version 1).

Every idea cites the gaps (M7) and evidence ids (M6) it rests on; every objection and rebuttal
cites evidence ids too. M8 verifies each citation against the evidence it was given and
discards output it cannot trace. ``mode`` says whether the roles were rules or a hosted model.
"""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from shared.schemas.analysis import Gap, TrendLabel
from shared.schemas.common import (
    CitationId,
    Contract,
    Count,
    Identifier,
    ShortText,
    Text,
    V1Contract,
    VersionTag,
)
from shared.schemas.ideas import EvidenceItem, StudentProfile

Role = Literal["ideator", "gap_analyst", "skeptic"]
Severity = Literal["fatal", "serious", "minor"]
Stop = Literal["converged", "max_rounds", "budget"]
Mode = Literal["deterministic", "hosted_model"]
Citations = Annotated[list[CitationId], Field(min_length=1, max_length=10)]
MAX_ROUNDS = 3


class IdeaDraft(Contract):
    idea_id: Identifier
    title: ShortText
    pitch: Annotated[str, Field(min_length=1, max_length=1200)]
    target_customer: ShortText
    niche_id: Identifier
    fit: ShortText  # why it suits this student's profile
    gap_ids: Annotated[list[Identifier], Field(min_length=1, max_length=5)]
    evidence_ids: Citations
    revision: Annotated[int, Field(strict=True, ge=1, le=MAX_ROUNDS + 1)] = 1


class GapNote(Contract):
    """Gap Analyst: an extra complaint or missing feature found in evidence."""

    note_id: Identifier
    idea_id: Identifier
    kind: Literal["complaint", "missing_feature"]
    text: ShortText
    evidence_ids: Citations


class Objection(Contract):
    """Skeptic: an argument against one idea, with the evidence behind it."""

    objection_id: Identifier
    idea_id: Identifier
    severity: Severity
    kind: Literal["competition", "saturation", "other"] = "other"
    text: ShortText
    evidence_ids: Citations
    round: Annotated[int, Field(strict=True, ge=1, le=MAX_ROUNDS)]


class Rebuttal(Contract):
    """Ideator: an answer to an objection. It counts only if it cites new, valid evidence."""

    objection_id: Identifier
    text: ShortText
    evidence_ids: Citations


class Turn(Contract):
    round: Annotated[int, Field(strict=True, ge=1, le=MAX_ROUNDS)]
    role: Role
    action: Literal["propose", "annotate", "object", "revise", "drop"]
    ids: list[Identifier]  # idea, note, objection or rebuttal ids produced or affected


class IdeaOutcome(Contract):
    idea: IdeaDraft
    status: Literal["survived", "dropped"]
    gap_notes: list[GapNote]
    objections: list[Objection]
    rebuttals: list[Rebuttal]
    open_objection_ids: list[Identifier]  # unanswered; M12 reviews them, M11 applies accepted ones
    dropped_because: ShortText | None = None


class IdeationRequest(V1Contract):
    run_id: Identifier
    profile: StudentProfile
    niche_id: Identifier | None = None
    gaps: Annotated[list[Gap], Field(min_length=1, max_length=30)]
    evidence: Annotated[list[EvidenceItem], Field(min_length=1, max_length=100)]
    trends: dict[Identifier, TrendLabel] = {}  # from M7, by niche id
    deterministic_only: bool = False
    max_ideas: Annotated[int, Field(strict=True, ge=1, le=8)] = 4
    max_rounds: Annotated[int, Field(strict=True, ge=1, le=MAX_ROUNDS)] = MAX_ROUNDS

    @model_validator(mode="after")
    def check_traceability(self) -> Self:
        ids = [e.evidence_id for e in self.evidence]
        if len(set(ids)) != len(ids):
            raise ValueError("evidence ids must be unique")
        gap_ids = [g.gap_id for g in self.gaps]
        if len(set(gap_ids)) != len(gap_ids):
            raise ValueError("gap ids must be unique")
        known = set(ids)
        for gap in self.gaps:
            if not known & set(gap.evidence_ids):
                raise ValueError(f"gap {gap.gap_id} cites no evidence that was supplied")
        return self


class IdeationResponse(V1Contract):
    run_id: Identifier
    mode: Mode
    roles_version: VersionTag
    rounds_run: Annotated[int, Field(strict=True, ge=0, le=MAX_ROUNDS)]
    stopped: Stop
    model_calls: Count
    discarded_outputs: Count  # role output that failed validation or cited unknown evidence
    survivors: list[IdeaOutcome]
    dropped: list[IdeaOutcome]
    turns: list[Turn]
    notes: list[Text] = []
