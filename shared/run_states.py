"""Legal run-state transitions shared by the orchestrator (M3) and persistence (M2)."""

from shared.schemas.runs import RunState

TERMINAL_STATES = frozenset({RunState.SUCCEEDED, RunState.FAILED, RunState.CANCELLED})

LEGAL_TRANSITIONS: dict[RunState, frozenset[RunState]] = {
    RunState.QUEUED: frozenset({RunState.RUNNING, RunState.FAILED, RunState.CANCELLED}),
    RunState.RUNNING: frozenset(
        {
            RunState.WAITING_FOR_ANSWER,
            RunState.WAITING_FOR_APPROVAL,
            RunState.SUCCEEDED,
            RunState.FAILED,
            RunState.CANCELLED,
        }
    ),
    RunState.WAITING_FOR_ANSWER: frozenset({RunState.RUNNING, RunState.FAILED, RunState.CANCELLED}),
    RunState.WAITING_FOR_APPROVAL: frozenset(
        {RunState.RUNNING, RunState.FAILED, RunState.CANCELLED}
    ),
    RunState.SUCCEEDED: frozenset(),
    RunState.FAILED: frozenset(),
    RunState.CANCELLED: frozenset(),
}


class IllegalTransition(ValueError):
    def __init__(self, source: RunState, target: RunState) -> None:
        super().__init__(f"illegal run transition {source.value} -> {target.value}")
        self.source = source
        self.target = target


def is_terminal(state: RunState) -> bool:
    return state in TERMINAL_STATES


def is_legal(source: RunState, target: RunState) -> bool:
    return target in LEGAL_TRANSITIONS[source]


def require_legal(source: RunState, target: RunState) -> None:
    if not is_legal(source, target):
        raise IllegalTransition(source, target)


def sources_for(target: RunState) -> frozenset[RunState]:
    """States from which ``target`` may be entered; used for compare-and-set updates."""
    return frozenset(state for state, targets in LEGAL_TRANSITIONS.items() if target in targets)
