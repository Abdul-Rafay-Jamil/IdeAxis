"""Run lifecycle, live progress, and AgenticOps telemetry."""

from enum import StrEnum
from typing import Self

from pydantic import AwareDatetime, model_validator

from shared.schemas.common import (
    Contract,
    Count,
    Identifier,
    NonNegative,
    PositiveInt,
    Text,
    V1Contract,
    VersionTag,
)
from shared.schemas.verdict import Verdict


class Workflow(StrEnum):
    DISCOVER = "discover"
    VALIDATE = "validate"
    CHALLENGE = "challenge"


class RunState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    WAITING_FOR_ANSWER = "waiting_for_answer"
    WAITING_FOR_APPROVAL = "waiting_for_approval"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class TraceKind(StrEnum):
    TOOL_CALL = "tool_call"
    LLM_CALL = "llm_call"
    DECISION = "decision"


class ProgressKind(StrEnum):
    STATUS = "status"
    AGENT = "agent"
    TOOL = "tool"
    SPEND = "spend"
    QUESTION = "question"
    APPROVAL = "approval"
    RESULT = "result"


class TraceRecord(V1Contract):
    run_id: Identifier
    step_id: PositiveInt
    parent_step: PositiveInt | None = None
    agent: Identifier
    kind: TraceKind
    tool: Identifier | None = None
    input: Text | None = None
    output: Text | None = None
    tokens_in: Count = 0
    tokens_out: Count = 0
    cost_usd: NonNegative = 0
    latency_ms: Count
    retries: Count = 0
    model: VersionTag | None = None
    cache_hit: bool = False
    error: Text | None = None
    ts: AwareDatetime


class TraceList(V1Contract):
    items: list[TraceRecord]


class RankedIdea(Contract):
    idea_id: Identifier
    title: Text
    debate_idea_id: Identifier | None = None
    reason: Text
    verdict: Verdict


class RunStatus(V1Contract):
    run_id: Identifier
    workflow: Workflow
    status: RunState
    updated_at: AwareDatetime
    cost_usd: NonNegative = 0
    verdict: Verdict | None = None
    ranked_ideas: list[RankedIdea] | None = None
    error: Text | None = None

    @model_validator(mode="after")
    def check_result(self) -> Self:
        if (self.error is not None) != (self.status == RunState.FAILED):
            raise ValueError("failed runs must report an error and other states cannot")
        if self.status != RunState.SUCCEEDED:
            if self.verdict is not None or self.ranked_ideas is not None:
                raise ValueError("only successful runs can carry a result")
        elif self.workflow == Workflow.VALIDATE:
            if self.verdict is None or self.ranked_ideas is not None:
                raise ValueError("successful Validate runs require a verdict only")
            if self.verdict.run_id != self.run_id:
                raise ValueError("Validate verdict must belong to the run")
        elif self.workflow == Workflow.CHALLENGE:
            if self.ranked_ideas is not None or (
                self.verdict is not None and self.verdict.run_id != self.run_id
            ):
                raise ValueError("a challenge can carry only its own revised verdict")
        elif self.ranked_ideas is None or self.verdict is not None:
            raise ValueError("successful Discover runs require a ranked list only")
        elif any(idea.idea_id != idea.verdict.idea_id for idea in self.ranked_ideas):
            raise ValueError("ranked idea verdict must belong to the idea")
        return self


class ProgressEvent(V1Contract):
    run_id: Identifier
    sequence: PositiveInt
    kind: ProgressKind
    status: RunState
    ts: AwareDatetime
    agent: Identifier | None = None
    tool: Identifier | None = None
    cost_usd: NonNegative | None = None
    estimated_cost_usd: NonNegative | None = None
    action_id: Identifier | None = None
    message: Text | None = None
