"""Replaceable interfaces the Validate workflow depends on."""

from collections.abc import Mapping
from typing import Protocol

from shared.schemas.critic import EvaluationContext
from shared.schemas.ideas import StudentProfile
from shared.schemas.internal import RunRecord
from shared.schemas.runs import ProgressKind, RunState, TraceRecord
from shared.schemas.scoring import EvidenceMode, EvidenceQuery, EvidenceResult, ScoringRequest
from shared.schemas.verdict import Dimension, Verdict, VerdictRequest


class WorkflowFailure(Exception):
    """A stable run failure with a redacted public explanation."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(code)
        self.code = code
        self.message = message


class TransientError(Exception):
    """A dependency failed in a way that a bounded retry may resolve."""


class EvidenceUnavailable(Exception):
    """The evidence provider cannot serve this query; retrying will not help."""


class VerdictRejected(Exception):
    """M11 refused the request or returned an unusable response."""


class BudgetExceeded(Exception):
    pass


class RunStore(Protocol):
    """What M3 needs from the run store. Implemented over HTTP by M2's internal API."""

    def get(self, run_id: str) -> RunRecord | None: ...
    def idea_text(self, run_id: str) -> str | None: ...
    def transition(self, run_id: str, target: RunState, message: str) -> bool: ...
    def finish_succeeded(
        self,
        run_id: str,
        verdict: Verdict,
        message: str,
        evaluation: EvaluationContext | None = None,
    ) -> bool: ...
    def finish_failed(self, run_id: str, error: str, message: str) -> bool: ...
    def append_event(
        self,
        run_id: str,
        kind: ProgressKind,
        message: str,
        *,
        agent: str | None = None,
        tool: str | None = None,
    ) -> object: ...
    def append_trace(self, record: TraceRecord) -> object: ...
    def stale(self, states: list[RunState], older_than_seconds: int) -> list[RunRecord]: ...


class ScoringCache(Protocol):
    def get(self, key: str) -> str | None: ...
    def set(self, key: str, value: str, ttl_seconds: int) -> None: ...


class EvidenceProvider(Protocol):
    """Future M6 retrieval (backed by M5 fetches). ``name`` is a version tag used in cache keys."""

    name: str
    mode: EvidenceMode

    async def retrieve(self, query: EvidenceQuery) -> EvidenceResult: ...


class ValidationAgent(Protocol):
    """One of the four future M9 agents. It returns raw JSON that M3 validates."""

    name: str
    dimensions: tuple[Dimension, ...]

    async def score(self, request: ScoringRequest) -> Mapping[str, object]: ...


class ScorerIdentity(Protocol):
    """Names the scorer behind the agents (model, revision, rubric set) for cache keys.

    Raises ``TransientError`` when it cannot be determined; the run then fails rather than
    reusing scores produced by a different model.
    """

    async def identity(self) -> str: ...


class FixtureScorerIdentity:
    async def identity(self) -> str:
        return "mock-scorer@v1"


class VerdictClient(Protocol):
    async def evaluate(self, request: VerdictRequest) -> Verdict: ...


class ClarificationPolicy(Protocol):
    """Decides whether the run must pause for the student. The answer endpoint is pending."""

    def questions(self, idea_text: str, profile: StudentProfile) -> list[str]: ...


class ApprovalGate(Protocol):
    """Decides whether an action needs explicit approval. The approve endpoint is pending."""

    def requires_approval(self, action: str, estimated_cost_usd: float) -> bool: ...


class BudgetGuard(Protocol):
    def charge(self, run_id: str, step: str, cost_usd: float) -> None:
        """Record a step and raise BudgetExceeded when a per-run limit would be crossed."""
        ...

    def release(self, run_id: str) -> None:
        """Forget a finished run's counters."""
        ...


class NoClarification:
    def questions(self, idea_text: str, profile: StudentProfile) -> list[str]:
        return []


class NoApprovalRequired:
    def requires_approval(self, action: str, estimated_cost_usd: float) -> bool:
        return False


class StepBudget:
    """Per-run step and spend ceilings, counted in process memory."""

    def __init__(self, max_steps: int = 40, max_cost_usd: float = 1.0) -> None:
        self._max_steps = max_steps
        self._max_cost = max_cost_usd
        self._steps: dict[str, int] = {}
        self._cost: dict[str, float] = {}

    def charge(self, run_id: str, step: str, cost_usd: float) -> None:
        steps = self._steps.get(run_id, 0) + 1
        cost = self._cost.get(run_id, 0.0) + cost_usd
        if steps > self._max_steps or cost > self._max_cost:
            raise BudgetExceeded(step)
        self._steps[run_id] = steps
        self._cost[run_id] = cost

    def release(self, run_id: str) -> None:
        self._steps.pop(run_id, None)
        self._cost.pop(run_id, None)
