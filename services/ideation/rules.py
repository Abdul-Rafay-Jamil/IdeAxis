"""Deterministic role implementations. Rules, no model: a fixture for the debate loop.

This is NOT a language model and does not invent anything: ideas are templates over M7 gaps, the
Gap Analyst and Skeptic match cue words and word overlap in the supplied evidence. Results from
this class must be labelled ``mode="deterministic"`` and are not evidence of model quality.
"""

import re
from typing import Literal

from services.ideation.roles import Context
from shared.schemas.ideas import EvidenceItem
from shared.schemas.ideation import (
    GapNote,
    IdeaDraft,
    Mode,
    Objection,
    Rebuttal,
)

VERSION = "m8-rules@v1"
_WORD = re.compile(r"[a-z][a-z0-9+#-]{3,}")
_COMPLAINT = re.compile(
    r"\b(tired of|too (?:slow|expensive|complex)|frustrat\w*|annoying|painful)\b"
)
_MISSING = re.compile(r"\b(lacks?|missing|no way to|without (?:a|an|the))\b")
OVERLAP = 0.30  # word overlap that makes another product look like the same idea
FATAL_PRODUCTS = 3  # this many similar products is fatal unless complaints back the idea
SERIOUS_PRODUCTS = 2


def _words(text: str) -> set[str]:
    return set(_WORD.findall(text.lower()))


def _quote(ctx: Context, evidence_ids: list[str]) -> str:
    return " ".join(ctx.evidence[i].quote for i in evidence_ids if i in ctx.evidence)


class RuleRoles:
    mode: Mode = "deterministic"
    version = VERSION

    def __init__(self) -> None:
        self.calls = 0

    async def propose(self, ctx: Context, count: int) -> list[IdeaDraft]:
        skills = {s.lower() for s in ctx.request.profile.skills}
        gaps = sorted(ctx.gaps.values(), key=lambda g: (-g.support, g.gap_id))
        if ctx.request.niche_id:
            gaps = [g for g in gaps if g.niche_id == ctx.request.niche_id]
        ideas: list[IdeaDraft] = []
        for n, gap in enumerate(gaps[:count], start=1):
            cited = [e for e in gap.evidence_ids if e in ctx.evidence][:5]
            overlap = sorted(skills & _words(_quote(ctx, cited) + " " + gap.statement))
            fit = (
                f"Uses your skills: {', '.join(overlap)}."
                if overlap
                else "No direct skill overlap found; check the stack before committing."
            )
            ideas.append(
                IdeaDraft(
                    idea_id=f"idea-{n}",
                    title=f"Address a {gap.kind.replace('_', ' ')} in {gap.niche_id}"[:256],
                    pitch=f"A focused product that responds to this gap: {gap.statement}",
                    target_customer=f"People active in {gap.niche_id}"[:256],
                    niche_id=gap.niche_id,
                    fit=fit[:256],
                    gap_ids=[gap.gap_id],
                    evidence_ids=cited,
                )
            )
        return ideas

    async def annotate(self, ctx: Context, ideas: list[IdeaDraft]) -> list[GapNote]:
        notes: list[GapNote] = []
        for idea in ideas:
            own = _words(f"{idea.title} {idea.pitch} {_quote(ctx, idea.evidence_ids)}")
            for item in ctx.request.evidence:
                if item.evidence_id in idea.evidence_ids or len(notes) >= 3 * len(ideas):
                    continue
                text = item.quote.lower()
                if len(own & _words(text)) < 3:
                    continue
                kind: Literal["complaint", "missing_feature"] | None = None
                if _COMPLAINT.search(text):
                    kind = "complaint"
                elif _MISSING.search(text):
                    kind = "missing_feature"
                if kind and sum(n.idea_id == idea.idea_id for n in notes) < 3:
                    notes.append(
                        GapNote(
                            note_id=f"note-{len(notes) + 1}",
                            idea_id=idea.idea_id,
                            kind=kind,
                            text=f"Related {kind.replace('_', ' ')} found in {item.card_id}.",
                            evidence_ids=[item.evidence_id],
                        )  # fmt: skip
                    )
        return notes

    def _similar(self, ctx: Context, idea: IdeaDraft) -> list[EvidenceItem]:
        own = _words(_quote(ctx, idea.evidence_ids))
        cards: dict[str, EvidenceItem] = {}
        for item in ctx.request.evidence:
            if item.evidence_id in idea.evidence_ids or item.card_id in cards:
                continue
            if any(e.startswith(item.card_id + "#") for e in idea.evidence_ids):
                continue  # another chunk of a card the idea already cites
            theirs = _words(item.quote)
            union = own | theirs
            if union and len(own & theirs) / len(union) >= OVERLAP:
                cards[item.card_id] = item
        return list(cards.values())

    async def object(
        self, ctx: Context, ideas: list[IdeaDraft], notes: list[GapNote], round_: int
    ) -> list[Objection]:
        out: list[Objection] = []
        for idea in ideas:
            if ctx.request.trends.get(idea.niche_id) == "saturated":
                out.append(
                    Objection(
                        objection_id=f"obj-{round_}-{len(out) + 1}",
                        idea_id=idea.idea_id,
                        severity="serious",
                        kind="saturation",
                        round=round_,
                        text="The niche is saturated, so new entrants face many existing products.",
                        evidence_ids=idea.evidence_ids[:2],
                    )  # fmt: skip
                )
            similar = self._similar(ctx, idea)
            if len(similar) >= SERIOUS_PRODUCTS:
                fatal = len(similar) >= FATAL_PRODUCTS
                out.append(
                    Objection(
                        objection_id=f"obj-{round_}-{len(out) + 1}",
                        idea_id=idea.idea_id,
                        severity="fatal" if fatal else "serious",
                        kind="competition",
                        round=round_,
                        text=f"{len(similar)} similar products already exist in the evidence.",
                        evidence_ids=[s.evidence_id for s in similar[:4]],
                    )  # fmt: skip
                )
        return out

    async def revise(
        self, ctx: Context, idea: IdeaDraft, objections: list[Objection], notes: list[GapNote]
    ) -> tuple[IdeaDraft, list[Rebuttal]] | None:
        backing = [e for n in notes for e in n.evidence_ids]
        rebuttals: list[Rebuttal] = []
        for obj in objections:
            if obj.severity == "fatal" and len(backing) < 2:
                continue  # a fatal objection needs complaints about the incumbents to answer it
            new = [e for e in (backing or idea.evidence_ids) if e not in obj.evidence_ids]
            if obj.severity != "fatal" and not new:
                new = [e for e in idea.evidence_ids if e not in obj.evidence_ids]
            if new:
                text = "Narrowed to the part the cited complaints show is unserved."
                rebuttal = Rebuttal(objection_id=obj.objection_id, text=text, evidence_ids=new[:3])
                rebuttals.append(rebuttal)
        if not rebuttals:
            return None
        revised = idea.model_copy(
            update={
                "revision": idea.revision + 1,
                "pitch": f"{idea.pitch} Narrowed to the underserved part of the problem.",
            }
        )
        return revised, rebuttals
