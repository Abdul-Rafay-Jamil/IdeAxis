"""Replaceable interfaces the Validate workflow depends on."""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from threading import Lock
from typing import Protocol

from shared.schemas.approvals import PauseApproval, RunClaim, StartRun, UnitsBudget
from shared.schemas.critic import EvaluationContext
from shared.schemas.ideas import StudentProfile
from shared.schemas.internal import RunRecord
from shared.schemas.replay import ReplayInputs
from shared.schemas.runs import DownstreamAttempt, ProgressKind, RunState, TraceRecord
from shared.schemas.scoring import EvidenceMode, EvidenceQuery, EvidenceResult, ScoringRequest
from shared.schemas.verdict import Dimension, Verdict, VerdictRequest


class DependencyFailure(Exception):
    def __init__(self, message: str, attempts: list[DownstreamAttempt] | None = None) -> None:
        super().__init__(message)
        self.attempts = attempts or []


class WorkflowFailure(Exception):
    """A stable run failure with a redacted public explanation."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(code)
        self.code = code
        self.message = message


class TransientError(DependencyFailure):
    """A dependency failed in a way that a bounded retry may resolve."""


class EvidenceUnavailable(DependencyFailure):
    """The evidence provider cannot serve this query; retrying will not help."""


class VerdictRejected(Exception):
    """M11 refused the request or returned an unusable response."""


class BudgetExceeded(Exception):
    pass


class RunStore(Protocol):
    """What M3 needs from the run store. Implemented over HTTP by M2's internal API."""

    def claim_run(self, run_id: str, body: StartRun) -> RunClaim: ...
    def reserve_budget(self, run_id: str, units: UnitsBudget) -> bool: ...
    def request_approval(self, run_id: str, body: PauseApproval) -> bool: ...
    def recover_approvals(self) -> list[str]: ...
    def get(self, run_id: str) -> RunRecord | None: ...
    def idea_text(self, run_id: str) -> str | None: ...
    def request_clarification(self, run_id: str, question: str) -> bool: ...
    def transition(self, run_id: str, target: RunState, message: str) -> bool: ...
    def finish_succeeded(
        self,
        run_id: str,
        verdict: Verdict,
        message: str,
        replay: ReplayInputs | None = None,
        *,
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
    def append_trace(self, record: TraceRecord) -> int | None: ...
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
    """Decides whether the run needs material context from the student."""

    def questions(self, idea_text: str, profile: StudentProfile) -> list[str]: ...


class ApprovalGate(Protocol):
    """Decides whether the safe pre-dispatch checkpoint needs approval."""

    def requires_approval(self, action: str, estimated_cost_usd: float) -> bool: ...


class BudgetGuard(Protocol):
    @property
    def limits(self) -> UnitsBudget: ...
    def charge(
        self,
        run_id: str,
        step: str,
        cost_usd: float = 0,
        *,
        steps: int = 1,
        calls: int = 0,
        pages: int = 0,
        tokens: int = 0,
    ) -> None:
        """Reserve units before work. Unknown or ambiguous attempts keep their reservation."""
        ...

    def release(self, run_id: str) -> None:
        """Forget a finished run's counters."""
        ...


class MaterialClarification:
    def questions(self, idea_text: str, profile: StudentProfile) -> list[str]:
        if re.fullmatch(
            r"(?:i (?:want|plan) to (?:build|make|create)\s+)?"
            r"(?:(?:a|an|the)\s+)?(?:(?:ai|web|mobile|software)\s+)?"
            r"(?:app|application|tool|website|platform|dashboard|bot)[.!?]?",
            idea_text.strip().lower(),
        ):
            return ["Who would use this, and what specific problem would it solve for them?"]
        return []


class NoClarification:
    def questions(self, idea_text: str, profile: StudentProfile) -> list[str]:
        return []


@dataclass(frozen=True)
class ConfiguredApproval:
    actions: frozenset[str]

    def requires_approval(self, action: str, estimated_cost_usd: float) -> bool:
        return action in self.actions


class NoApprovalRequired:
    def requires_approval(self, action: str, estimated_cost_usd: float) -> bool:
        return False


@dataclass(frozen=True)
class BudgetUnits:
    steps: int = 0
    calls: int = 0
    pages: int = 0
    tokens: int = 0
    cost: Decimal = Decimal(0)

    def values(self) -> tuple[Decimal, ...]:
        return tuple(
            Decimal(value) for value in (self.steps, self.calls, self.pages, self.tokens, self.cost)
        )


class StepBudget:
    """Atomic per-run reservations, scoped to the worker that won the run CAS."""

    def __init__(
        self,
        max_steps: int = 40,
        max_cost_usd: float = 1.0,
        *,
        max_calls: int = 40,
        max_pages: int = 4,
        max_tokens: int = 9600,
        max_input_tokens: int = 96000,
        max_model_calls: int = 24,
    ) -> None:
        self._limits = BudgetUnits(
            max_steps, max_calls, max_pages, max_tokens, Decimal(str(max_cost_usd))
        )
        self._used: dict[str, BudgetUnits] = {}
        self._lock = Lock()
        self._durable_limits = UnitsBudget(
            steps=max_steps,
            calls=max_calls,
            pages=max_pages,
            completion_tokens=max_tokens,
            input_tokens=max_input_tokens,
            model_calls=max_model_calls,
            cost_microusd=int(Decimal(str(max_cost_usd)) * 1_000_000),
        )

    @property
    def limits(self) -> UnitsBudget:
        return self._durable_limits

    def charge(
        self,
        run_id: str,
        step: str,
        cost_usd: float = 0,
        *,
        steps: int = 1,
        calls: int = 0,
        pages: int = 0,
        tokens: int = 0,
    ) -> None:
        units = BudgetUnits(steps, calls, pages, tokens, Decimal(str(cost_usd)))
        if not units.cost.is_finite() or any(value < 0 for value in units.values()):
            raise ValueError("budget charges must be finite and nonnegative")
        with self._lock:
            old = self._used.get(run_id, BudgetUnits())
            proposed = BudgetUnits(
                old.steps + steps,
                old.calls + calls,
                old.pages + pages,
                old.tokens + tokens,
                old.cost + units.cost,
            )
            if any(
                total > cap
                for total, cap in zip(proposed.values(), self._limits.values(), strict=True)
            ):
                raise BudgetExceeded(step)
            self._used[run_id] = proposed

    def release(self, run_id: str) -> None:
        with self._lock:
            self._used.pop(run_id, None)
