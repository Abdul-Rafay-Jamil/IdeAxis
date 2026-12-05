"""M2 internal HTTP API. Reachable only from M1 and M3 (token plus NetworkPolicy)."""

from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from services.profile.container import ProfileContainer
from services.profile.repositories import utc_now
from shared.errors import ApprovalNotPending, NotFound
from shared.http import ApiError, ErrorEnvelope
from shared.internal import require_internal_token
from shared.run_states import TERMINAL_STATES
from shared.schemas.api import (
    Credentials,
    IdeaList,
    IdeaVersionList,
    LoginRequest,
    ProfileInput,
    RegisterResponse,
    RunView,
    TokenResponse,
)
from shared.schemas.challenge import ChallengeAccepted, ChallengeSubmission, FinishChallenge
from shared.schemas.common import Identifier
from shared.schemas.critic import EvaluationContext
from shared.schemas.discovery import (
    DiscoverAccepted,
    DiscoverSubmission,
    DiscoveryApproval,
)
from shared.schemas.ideas import StudentProfile
from shared.schemas.internal import (
    Ack,
    CacheHit,
    CacheKey,
    CacheValue,
    EventAppend,
    EventList,
    FinishDiscovery,
    FinishFailed,
    FinishSucceeded,
    IdeaText,
    RateLimitRequest,
    RunRecord,
    RunStatusView,
    StaleRuns,
    SubmissionView,
    SubmitRequest,
    TokenCheck,
    Transition,
    UserRef,
)
from shared.schemas.runs import RunState, TraceList, TraceRecord, Workflow
from shared.schemas.verdict import Verdict

_ERRORS = {code: {"model": ErrorEnvelope} for code in (401, 404, 409, 422)}


def build_router(container: ProfileContainer) -> APIRouter:
    guard = require_internal_token(container.settings.internal_token.get_secret_value())
    router = APIRouter(prefix="/internal", dependencies=[Depends(guard)], responses=_ERRORS)  # type: ignore[arg-type]
    runs = container.runs

    # --- accounts ---
    @router.post("/auth/register", status_code=201, response_model=RegisterResponse)
    def register(body: Credentials) -> RegisterResponse:
        user = container.accounts.register(body.email, body.password)
        return RegisterResponse(user_id=user.id, email=user.email)

    @router.post("/auth/login", response_model=TokenResponse)
    def login(body: LoginRequest) -> TokenResponse:
        token, expires_in = container.accounts.login(body.email, body.password)
        return TokenResponse(access_token=token, expires_in=expires_in)

    @router.post("/auth/authenticate", response_model=UserRef)
    def authenticate(body: TokenCheck) -> UserRef:
        return UserRef(user_id=container.accounts.authenticate(body.token))

    # --- user-scoped resources (the user id comes from M1's authenticated session) ---
    @router.get("/users/{user_id}/profile", response_model=StudentProfile)
    def get_profile(user_id: Identifier) -> StudentProfile:
        return container.profiles.get(user_id)

    @router.put("/users/{user_id}/profile", response_model=StudentProfile)
    def put_profile(user_id: Identifier, body: ProfileInput) -> StudentProfile:
        return container.profiles.put(user_id, body)

    @router.post("/users/{user_id}/submissions", response_model=SubmissionView)
    def submit(user_id: Identifier, body: SubmitRequest) -> SubmissionView:
        result = container.validation.submit(user_id, body.request, body.idempotency_key)
        run = result.run
        assert run.idea_id is not None and run.idea_version is not None
        return SubmissionView(
            run_id=run.id,
            idea_id=run.idea_id,
            idea_version=run.idea_version,
            status=run.status,
            evidence_mode=run.evidence_mode,
            created=result.created,
        )

    @router.post("/users/{user_id}/discoveries", response_model=DiscoverAccepted)
    def discover(user_id: Identifier, body: DiscoverSubmission) -> DiscoverAccepted:
        run = container.validation.discover(user_id, body.request, body.idempotency_key)
        return DiscoverAccepted(run_id=run.id, status=run.status)

    @router.post("/users/{user_id}/runs/{run_id}/approval", response_model=DiscoverAccepted)
    def approve(
        user_id: Identifier, run_id: Identifier, body: DiscoveryApproval
    ) -> DiscoverAccepted:
        record = container.reads.authorize_run(user_id, run_id)
        if record.workflow != Workflow.DISCOVER:
            raise NotFound
        if not runs.decide_discovery(run_id, user_id, body.approve):
            raise ApprovalNotPending
        return DiscoverAccepted(
            run_id=run_id,
            status=RunState.QUEUED if body.approve else RunState.CANCELLED,
        )

    @router.get("/users/{user_id}/runs/{run_id}/traces", response_model=TraceList)
    def traces(user_id: Identifier, run_id: Identifier) -> TraceList:
        container.reads.authorize_run(user_id, run_id)
        return TraceList(items=runs.traces(run_id))

    @router.get("/users/{user_id}/runs/{run_id}", response_model=RunView)
    def run_view(user_id: Identifier, run_id: Identifier) -> RunView:
        return container.reads.run_view(user_id, run_id)

    @router.get("/users/{user_id}/runs/{run_id}/events", response_model=EventList)
    def user_events(
        user_id: Identifier, run_id: Identifier, after: Annotated[int, Query(ge=0)] = 0
    ) -> EventList:
        container.reads.authorize_run(user_id, run_id)
        return EventList(events=container.reads.events_after(run_id, after))

    @router.get("/users/{user_id}/runs/{run_id}/status", response_model=RunStatusView)
    def user_run_status(user_id: Identifier, run_id: Identifier) -> RunStatusView:
        container.reads.authorize_run(user_id, run_id)
        return RunStatusView(status=container.reads.run_status(run_id))

    @router.post("/users/{user_id}/ideas/{idea_id}/challenge", response_model=ChallengeAccepted)
    def challenge(
        user_id: Identifier, idea_id: Identifier, body: ChallengeSubmission
    ) -> ChallengeAccepted:
        run = container.validation.challenge(user_id, idea_id, body.request, body.idempotency_key)
        return ChallengeAccepted(run_id=run.id, status=run.status)

    @router.get("/users/{user_id}/ideas", response_model=IdeaList)
    def ideas(user_id: Identifier) -> IdeaList:
        return container.reads.ideas(user_id)

    @router.get("/users/{user_id}/ideas/{idea_id}/versions", response_model=IdeaVersionList)
    def versions(user_id: Identifier, idea_id: Identifier) -> IdeaVersionList:
        return container.reads.versions(user_id, idea_id)

    # --- run store used by M3 ---
    @router.get("/runs/stale", response_model=StaleRuns)
    def stale(
        states: Annotated[list[RunState], Query()],
        older_than_seconds: Annotated[int, Query(ge=1)],
    ) -> StaleRuns:
        cutoff = utc_now() - timedelta(seconds=older_than_seconds)
        wanted = [state for state in states if state not in TERMINAL_STATES]
        return StaleRuns(runs=runs.stale(wanted, cutoff))

    @router.get("/runs/{run_id}", response_model=RunRecord)
    def get_run(run_id: Identifier) -> RunRecord:
        record = runs.get(run_id)
        if record is None:
            raise NotFound
        return record

    @router.get("/runs/{run_id}/evaluations/{idea_id}", response_model=EvaluationContext)
    def evaluation(run_id: Identifier, idea_id: Identifier) -> EvaluationContext:
        result = runs.evaluation(run_id, idea_id)
        if result is None:
            raise NotFound
        return result

    @router.get("/runs/{run_id}/idea-text", response_model=IdeaText)
    def idea_text(run_id: Identifier) -> IdeaText:
        record = runs.get(run_id)
        if record is None or record.idea_id is None or record.idea_version is None:
            raise NotFound
        text = container.ideas.version_text(record.idea_id, record.idea_version)
        if text is None:
            raise NotFound
        return IdeaText(text=text)

    @router.post("/runs/{run_id}/transition", response_model=Ack)
    def transition(run_id: Identifier, body: Transition) -> Ack:
        # Terminal states carry a result, so they are reachable only through succeed or fail.
        if body.target not in {
            RunState.RUNNING,
            RunState.WAITING_FOR_ANSWER,
            RunState.WAITING_FOR_APPROVAL,
        }:
            raise ApiError(422, "invalid_request")
        return Ack(ok=runs.transition(run_id, body.target, body.message))

    @router.post("/runs/{run_id}/succeed", response_model=Ack)
    def succeed(run_id: Identifier, body: FinishSucceeded) -> Ack:
        record = runs.get(run_id)
        if record is None:
            raise NotFound
        verdict = body.verdict
        if record.workflow != Workflow.VALIDATE or (
            verdict.run_id,
            verdict.idea_id,
            verdict.version,
        ) != (
            record.id,
            record.idea_id,
            record.idea_version,
        ):
            raise ApiError(422, "invalid_request")
        if not evaluation_matches(body.evaluation, verdict, record):
            raise ApiError(422, "invalid_request")
        return Ack(ok=runs.finish_succeeded(run_id, verdict, body.message, body.evaluation))

    @router.post("/runs/{run_id}/discover-result", response_model=Ack)
    def discover_result(run_id: Identifier, body: FinishDiscovery) -> Ack:
        record = runs.get(run_id)
        if record is None or record.discover_request is None:
            raise NotFound
        if (
            len(body.ranked_ideas) > record.discover_request.max_ideas
            or (body.debate and body.debate.run_id != run_id)
            or set(body.evaluations) - {idea.idea_id for idea in body.ranked_ideas}
            or any(
                idea.verdict.run_id != run_id
                or not evaluation_matches(
                    body.evaluations.get(idea.idea_id),
                    idea.verdict,
                    record,
                )
                for idea in body.ranked_ideas
            )
        ):
            raise ApiError(422, "invalid_request")
        return Ack(ok=runs.finish_discovery(run_id, body))

    @router.post("/runs/{run_id}/challenge-result", response_model=Ack)
    def challenge_result(run_id: Identifier, body: FinishChallenge) -> Ack:
        record = runs.get(run_id)
        if record is None or record.challenge_request is None or record.idea_version is None:
            raise NotFound
        result = body.result
        verdict = result.verdict
        if (
            result.request != record.challenge_request
            or result.review.run_id != run_id
            or result.review.idea_id != record.idea_id
            or (body.evaluation is None) != (verdict is None)
            or (
                verdict is not None
                and (
                    (verdict.run_id, verdict.idea_id, verdict.version)
                    != (run_id, record.idea_id, result.request.version + 1)
                    or not evaluation_matches(body.evaluation, verdict, record)
                )
            )
        ):
            raise ApiError(422, "invalid_request")
        return Ack(ok=runs.finish_challenge(run_id, body))

    @router.post("/runs/{run_id}/fail", response_model=Ack)
    def fail(run_id: Identifier, body: FinishFailed) -> Ack:
        return Ack(ok=runs.finish_failed(run_id, body.error, body.message))

    @router.post("/runs/{run_id}/events", response_model=Ack)
    def append_event(run_id: Identifier, body: EventAppend) -> Ack:
        event = runs.append_event(run_id, body.kind, body.message, agent=body.agent, tool=body.tool)
        return Ack(ok=event is not None)

    @router.post("/runs/{run_id}/traces", response_model=Ack)
    def append_trace(run_id: Identifier, body: TraceRecord) -> Ack:
        if body.run_id != run_id:
            raise NotFound
        return Ack(ok=runs.append_trace(body) is not None)

    # --- cache and rate limiting (Redis is owned by M2) ---
    @router.get("/cache/{key}", response_model=CacheHit)
    def cache_get(key: CacheKey) -> CacheHit:
        return CacheHit(value=container.cache.get(key))

    @router.put("/cache/{key}", response_model=Ack)
    def cache_put(key: CacheKey, body: CacheValue) -> Ack:
        container.cache.set(key, body.value, body.ttl_seconds)
        return Ack(ok=True)

    @router.post("/ratelimit", response_model=Ack)
    def rate_limit(body: RateLimitRequest) -> Ack:
        allowed = container.limiter.allow(
            body.bucket, body.subject, body.limit, body.window_seconds
        )
        return Ack(ok=allowed)

    return router


def evaluation_matches(
    context: EvaluationContext | None,
    verdict: Verdict,
    record: RunRecord,
) -> bool:
    if context is None:
        return True
    baseline = context.baseline
    return (baseline.run_id, baseline.idea_id, baseline.version) == (
        verdict.run_id,
        verdict.idea_id,
        verdict.version,
    ) and baseline.profile == record.profile
