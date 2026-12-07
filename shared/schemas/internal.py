"""Internal service-to-service contracts between M1, M2 and M3 (version 1).

These are never exposed to browsers. Internal routes require the ``X-Internal-Token`` header and
are additionally restricted by NetworkPolicy.
"""

from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, StringConstraints

from shared.schemas.api import ValidateRequest
from shared.schemas.challenge import ClaimChallenge
from shared.schemas.clarification import AnswerText
from shared.schemas.common import (
    Contract,
    Identifier,
    NonNegative,
    PositiveInt,
    Text,
    V1Contract,
)
from shared.schemas.critic import EvaluationContext
from shared.schemas.discovery import DiscoverRequest, DiscoveryResult
from shared.schemas.ideas import StudentProfile
from shared.schemas.replay import ReplayInputs
from shared.schemas.runs import ProgressEvent, ProgressKind, RunState, Workflow
from shared.schemas.verdict import Verdict

CacheKey = Annotated[str, StringConstraints(pattern=r"^ideaxis:v1:[a-z]+:[a-f0-9]{64}$")]


class RunRecord(V1Contract):
    """A stored run, including the profile snapshot it started with."""

    id: Identifier
    user_id: Identifier
    idea_id: Identifier | None
    idea_version: PositiveInt | None
    workflow: Workflow
    discover_request: DiscoverRequest | None = None
    challenge_request: ClaimChallenge | None = None
    clarification_answer: AnswerText | None = None
    clarification_question: str | None = None
    status: RunState
    profile_version: PositiveInt
    profile: StudentProfile
    evidence_mode: Literal["mock", "live"]
    cost_usd: NonNegative
    error: Text | None
    request_fingerprint: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")] | None = None
    created_at: AwareDatetime
    updated_at: AwareDatetime


class TokenCheck(Contract):
    token: Annotated[str, StringConstraints(min_length=1, max_length=4096)]


class UserRef(V1Contract):
    user_id: Identifier


class SubmitRequest(Contract):
    request: ValidateRequest
    idempotency_key: Identifier | None = None


class SubmissionView(V1Contract):
    run_id: Identifier
    idea_id: Identifier
    idea_version: PositiveInt
    status: RunState
    evidence_mode: Literal["mock", "live"]
    created: bool


class Ack(V1Contract):
    ok: bool


class TraceAppend(Ack):
    step_id: PositiveInt | None = None


class Transition(Contract):
    target: RunState
    message: Text


class FinishSucceeded(Contract):
    verdict: Verdict
    replay: ReplayInputs | None = None
    message: Text
    evaluation: EvaluationContext | None = None


class FinishDiscovery(DiscoveryResult):
    evaluations: dict[Identifier, EvaluationContext] = {}


class FinishFailed(Contract):
    error: Text
    message: Text


class EventAppend(Contract):
    kind: ProgressKind
    message: Text
    agent: Identifier | None = None
    tool: Identifier | None = None


class EventList(V1Contract):
    events: list[ProgressEvent]


class IdeaText(V1Contract):
    text: Text


class CacheValue(Contract):
    value: Annotated[str, StringConstraints(max_length=262144)]
    ttl_seconds: Annotated[int, Field(strict=True, gt=0, le=86400)]


class CacheHit(V1Contract):
    value: str | None


class RateLimitRequest(Contract):
    bucket: Annotated[str, StringConstraints(pattern=r"^[a-z_]{1,32}$")]
    subject: Annotated[str, StringConstraints(min_length=1, max_length=256)]
    limit: PositiveInt
    window_seconds: PositiveInt


class RunStatusView(V1Contract):
    status: RunState | None


class StaleRuns(V1Contract):
    runs: list[RunRecord]


class ExecuteAccepted(V1Contract):
    run_id: Identifier
    accepted: bool
