"""The three debate roles as a port. Rules and a hosted model are two implementations.

M8 never depends on which model is behind a role, so swapping in the fine-tuned model or any
other changes no M8 code: only the ``RoleModel`` that is constructed.
"""

from dataclasses import dataclass, field
from typing import Protocol

from shared.schemas.analysis import Gap
from shared.schemas.ideas import EvidenceItem
from shared.schemas.ideation import (
    GapNote,
    IdeaDraft,
    IdeationRequest,
    Mode,
    Objection,
    Rebuttal,
)


@dataclass
class Context:
    request: IdeationRequest
    evidence: dict[str, EvidenceItem] = field(default_factory=dict)
    gaps: dict[str, Gap] = field(default_factory=dict)

    @classmethod
    def of(cls, request: IdeationRequest) -> "Context":
        return cls(
            request,
            {e.evidence_id: e for e in request.evidence},
            {g.gap_id: g for g in request.gaps},
        )


class RoleModel(Protocol):
    mode: Mode
    version: str
    calls: int  # model calls made so far (0 for rules)

    async def propose(self, ctx: Context, count: int) -> list[IdeaDraft]: ...

    async def annotate(self, ctx: Context, ideas: list[IdeaDraft]) -> list[GapNote]: ...

    async def object(
        self, ctx: Context, ideas: list[IdeaDraft], notes: list[GapNote], round_: int
    ) -> list[Objection]: ...

    async def revise(
        self, ctx: Context, idea: IdeaDraft, objections: list[Objection], notes: list[GapNote]
    ) -> tuple[IdeaDraft, list[Rebuttal]] | None: ...


class BudgetExhausted(Exception):
    """A role needed another model call after the run's call budget was spent."""


class ModelUnavailable(Exception):
    """The hosted model could not be reached or refused the call (M5 error, quota, no key)."""
