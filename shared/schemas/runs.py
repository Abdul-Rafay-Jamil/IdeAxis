"""Run lifecycle, live progress, and AgenticOps telemetry."""

from enum import StrEnum

from pydantic import AwareDatetime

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


class RankedIdea(Contract):
    idea_id: Identifier
    title: Text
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
