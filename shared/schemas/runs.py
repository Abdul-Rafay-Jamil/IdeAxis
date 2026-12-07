"""Run lifecycle, live progress, and AgenticOps telemetry."""

from enum import StrEnum
from typing import Annotated, Self

from pydantic import AwareDatetime, Field, model_validator

from shared.schemas.common import (
    CitationId,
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


class TraceModule(StrEnum):
    ORCHESTRATOR = "m3"
    KNOWLEDGE = "m6"
    SCORERS = "m9"
    MODEL = "m10"
    TOOLS = "m5"
    VERDICT = "m11"


class TraceOutcome(StrEnum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    CANCELLED = "cancelled"


class TraceCache(StrEnum):
    HIT = "hit"
    MISS = "miss"
    INVALID = "invalid"


class DownstreamAttempt(Contract):
    module: TraceModule
    operation: Identifier
    started_at: AwareDatetime
    finished_at: AwareDatetime
    latency_ms: Count
    outcome: TraceOutcome
    model: VersionTag | None = None
    fallback_used: bool | None = None
    tokens_in: Count | None = None
    tokens_out: Count | None = None
    cost_usd: NonNegative | None = None

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.finished_at < self.started_at:
            raise ValueError("attempt timestamps must be ordered")
        return self


class AttemptReports(Contract):
    attempts: Annotated[list[DownstreamAttempt], Field(max_length=16)] = []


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

    # Optional structured telemetry keeps existing stored v1 records readable.
    trace_id: Identifier | None = None
    module: TraceModule | None = None
    operation: Identifier | None = None
    started_at: AwareDatetime | None = None
    finished_at: AwareDatetime | None = None
    outcome: TraceOutcome | None = None
    cache_status: TraceCache | None = None
    timed_out_attempts: Count | None = None
    prompt_version: VersionTag | None = None
    rubrics_version: VersionTag | None = None
    rubric_versions: list[VersionTag] | None = None
    config_version: VersionTag | None = None
    engine_version: VersionTag | None = None
    evidence_ids: Annotated[list[CitationId], Field(max_length=100)] | None = None
    models: Annotated[list[VersionTag], Field(max_length=8)] | None = None
    pages: Count | None = None
    calls: Count | None = None
    model_calls: Count | None = None
    steps: Count | None = None
    fallback_count: Count | None = None
    blocked_injections: Count | None = None
    attempt: PositiveInt | None = None
    fallback_used: bool | None = None
    error_category: Identifier | None = None
    usage_incomplete: bool = False
    tokens_measured: bool | None = None
    cost_measured: bool | None = None
    attempt_tokens_in: Count | None = None
    attempt_tokens_out: Count | None = None
    attempt_cost_usd: NonNegative | None = None

    @model_validator(mode="after")
    def check_structured_step(self) -> Self:
        if self.trace_id is None:
            return self
        if None in (self.module, self.operation, self.outcome, self.started_at, self.finished_at):
            raise ValueError("structured traces require an operation, outcome and time range")
        assert self.started_at is not None and self.finished_at is not None
        if self.started_at > self.finished_at or self.finished_at != self.ts:
            raise ValueError("trace timestamps must be ordered and end at ts")
        if (self.outcome == TraceOutcome.SUCCEEDED) != (self.error_category is None):
            raise ValueError("unsuccessful structured traces require an error category")
        if self.input is not None or self.error != self.error_category:
            raise ValueError("structured traces cannot include raw inputs or errors")
        if self.cache_hit != (self.cache_status == TraceCache.HIT):
            raise ValueError("structured cache status and cache_hit disagree")
        return self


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
