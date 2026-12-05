"""The bounded debate: Ideator proposes, Gap Analyst adds, Skeptic objects, Ideator answers.

The rules here do not depend on who plays a role:

* at most ``max_rounds`` (never more than 3) rounds of object-then-revise;
* every idea, note, objection and rebuttal must cite evidence ids that were supplied, and an idea
  must cite at least one evidence id of each gap it claims. Anything else is discarded and counted;
* a rebuttal resolves an objection only when it cites at least one *new* valid evidence id;
* an idea with an unresolved *fatal* objection after the Ideator's answer is dropped. Dropped
  ideas stay in the response with their objections, so the trace shows why.

M12 later checks that cited evidence really supports each claim; this module only checks that
citations exist and are traceable.
"""

from collections.abc import Sequence

from services.ideation.roles import BudgetExhausted, Context, RoleModel
from shared.schemas.ideation import (
    MAX_ROUNDS,
    GapNote,
    IdeaDraft,
    IdeaOutcome,
    IdeationRequest,
    IdeationResponse,
    Objection,
    Rebuttal,
    Stop,
    Turn,
)


class _State:
    def __init__(self, ctx: Context) -> None:
        self.ctx = ctx
        self.order: list[str] = []
        self.ideas: dict[str, IdeaDraft] = {}
        self.dropped: dict[str, str] = {}
        self.defeated: dict[str, IdeaDraft] = {}
        self.notes: dict[str, list[GapNote]] = {}
        self.objections: dict[str, list[Objection]] = {}
        self.rebuttals: dict[str, list[Rebuttal]] = {}
        self.resolved: set[str] = set()
        self.turns: list[Turn] = []
        self.discarded = 0

    # -- citation checks -------------------------------------------------------------------
    def known(self, ids: Sequence[str]) -> bool:
        return bool(ids) and all(i in self.ctx.evidence for i in ids)

    def idea_ok(self, idea: IdeaDraft, *, existing: bool) -> bool:
        gaps = [self.ctx.gaps.get(g) for g in idea.gap_ids]
        if any(g is None for g in gaps) or not self.known(idea.evidence_ids):
            return False
        if idea.niche_id not in {g.niche_id for g in gaps if g}:
            return False
        if not all(set(g.evidence_ids) & set(idea.evidence_ids) for g in gaps if g):
            return False  # an idea must cite evidence of every gap it claims
        return (idea.idea_id in self.ideas) == existing

    def active(self) -> list[IdeaDraft]:
        return [self.ideas[i] for i in self.order if i in self.ideas]

    def open_objections(self, idea_id: str) -> list[Objection]:
        return [o for o in self.objections.get(idea_id, []) if o.objection_id not in self.resolved]


def _turn(state: _State, round_: int, role: str, action: str, ids: list[str]) -> None:
    if ids:
        state.turns.append(Turn(round=round_, role=role, action=action, ids=ids))  # type: ignore[arg-type]


async def run_debate(
    request: IdeationRequest, roles: RoleModel, *, roles_version: str | None = None
) -> IdeationResponse:
    ctx = Context.of(request)
    state = _State(ctx)
    stopped: Stop = "max_rounds"
    rounds = 0
    try:
        stopped, rounds = await _debate(state, request, roles)
    except BudgetExhausted:
        stopped = "budget"
        rounds = max((t.round for t in state.turns), default=0)
    survivors = [_outcome(state, i, "survived") for i in state.order if i in state.ideas]
    dropped = [_outcome(state, i, "dropped") for i in state.order if i in state.dropped]
    notes = ["The debate was cut short by the model-call budget."] if stopped == "budget" else []
    if not survivors and not dropped:
        notes.append("No valid idea was proposed from the supplied gaps and evidence.")
    return IdeationResponse(
        run_id=request.run_id,
        mode=roles.mode,
        roles_version=roles_version or roles.version,
        rounds_run=min(rounds, MAX_ROUNDS),
        stopped=stopped,
        model_calls=roles.calls,
        discarded_outputs=state.discarded + getattr(roles, "invalid", 0),
        survivors=survivors,
        dropped=dropped,
        turns=state.turns,
        notes=notes,
    )


async def _debate(state: _State, request: IdeationRequest, roles: RoleModel) -> tuple[Stop, int]:
    ctx = state.ctx
    proposed = await roles.propose(ctx, request.max_ideas)
    for idea in proposed:
        if len(state.ideas) < request.max_ideas and state.idea_ok(idea, existing=False):
            state.ideas[idea.idea_id] = idea
            state.order.append(idea.idea_id)
        else:
            state.discarded += 1
    _turn(state, 1, "ideator", "propose", list(state.ideas))
    if not state.ideas:
        return "converged", 0
    for note in await roles.annotate(ctx, state.active()):
        if note.idea_id in state.ideas and state.known(note.evidence_ids):
            state.notes.setdefault(note.idea_id, []).append(note)
        else:
            state.discarded += 1
    _turn(state, 1, "gap_analyst", "annotate", [n.note_id for v in state.notes.values() for n in v])

    for round_ in range(1, request.max_rounds + 1):
        fresh = await _object(state, roles, round_)
        if not fresh:
            return "converged", round_
        await _revise(state, roles, round_)
        _drop_defeated(state, round_)
        if not state.ideas:
            return "converged", round_
    return "max_rounds", request.max_rounds


async def _object(state: _State, roles: RoleModel, round_: int) -> list[Objection]:
    notes = [n for ideas in state.notes.values() for n in ideas]
    fresh: list[Objection] = []
    seen = {(o.idea_id, o.text) for v in state.objections.values() for o in v}
    taken = {o.objection_id for v in state.objections.values() for o in v}
    for obj in await roles.object(state.ctx, state.active(), notes, round_):
        if obj.idea_id not in state.ideas or not state.known(obj.evidence_ids):
            state.discarded += 1
        elif obj.objection_id in taken or obj.round != round_:
            state.discarded += 1
        elif (obj.idea_id, obj.text) not in seen:  # a repeated objection adds nothing
            state.objections.setdefault(obj.idea_id, []).append(obj)
            taken.add(obj.objection_id)
            seen.add((obj.idea_id, obj.text))
            fresh.append(obj)
    _turn(state, round_, "skeptic", "object", [o.objection_id for o in fresh])
    return fresh


async def _revise(state: _State, roles: RoleModel, round_: int) -> None:
    for idea in state.active():
        pending = state.open_objections(idea.idea_id)
        if not pending:
            continue
        answer = await roles.revise(state.ctx, idea, pending, state.notes.get(idea.idea_id, []))
        if answer is None:
            continue
        revised, rebuttals = answer
        by_id = {o.objection_id: o for o in pending}
        ok = [
            r
            for r in rebuttals
            if r.objection_id in by_id
            and state.known(r.evidence_ids)
            and set(r.evidence_ids) - set(by_id[r.objection_id].evidence_ids)
        ]
        state.discarded += len(rebuttals) - len(ok)
        if revised.idea_id == idea.idea_id and state.idea_ok(revised, existing=True):
            state.ideas[idea.idea_id] = revised
        else:
            state.discarded += 1
        state.rebuttals.setdefault(idea.idea_id, []).extend(ok)
        state.resolved.update(r.objection_id for r in ok)
        _turn(state, round_, "ideator", "revise", [r.objection_id for r in ok] or [idea.idea_id])


def _drop_defeated(state: _State, round_: int) -> None:
    gone: list[str] = []
    for idea_id in list(state.ideas):
        if any(o.severity == "fatal" for o in state.open_objections(idea_id)):
            state.dropped[idea_id] = "defeated by a fatal objection with cited evidence"
            state.defeated[idea_id] = state.ideas.pop(idea_id)
            gone.append(idea_id)
    _turn(state, round_, "skeptic", "drop", gone)


def _outcome(state: _State, idea_id: str, status: str) -> IdeaOutcome:
    kept = status == "survived"
    idea = state.ideas[idea_id] if kept else state.defeated[idea_id]
    return IdeaOutcome(
        idea=idea,
        status=status,  # type: ignore[arg-type]
        gap_notes=state.notes.get(idea_id, []),
        objections=state.objections.get(idea_id, []),
        rebuttals=state.rebuttals.get(idea_id, []),
        open_objection_ids=[o.objection_id for o in state.open_objections(idea_id)],
        dropped_because=None if kept else state.dropped[idea_id],
    )
