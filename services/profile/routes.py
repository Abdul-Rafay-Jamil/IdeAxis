"""M2 internal HTTP API. Reachable only from M1 and M3 (token plus NetworkPolicy)."""

from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from services.profile.agenticops import AgenticOpsReads
from services.profile.container import ProfileContainer
from services.profile.evaluation import read_reports
from services.profile.repositories import InvalidTraceParent, utc_now
from shared.errors import ApprovalNotPending, ClarificationNotPending, NotFound
from shared.http import ApiError, ErrorEnvelope
from shared.internal import require_internal_token
from shared.run_states import TERMINAL_STATES
from shared.schemas.agenticops import (
    OperationalMetrics,
    RunMetrics,
    RunPage,
    RunTelemetry,
    TracePage,
)
from shared.schemas.api import (
    BrowserSession,
    Credentials,
    EvaluationDetail,
    IdeaList,
    IdeaVersionList,
    LoginRequest,
    OnboardingDraft,
    OnboardingState,
    ProfileInput,
    RegisterResponse,
    RunView,
    TokenResponse,
)
from shared.schemas.approvals import (
    ApprovalDecision,
    ApprovalRead,
    ApprovalRecovery,
    ApprovalView,
    PauseApproval,
    RunClaim,
    StartRun,
    UnitsBudget,
)
from shared.schemas.challenge import ChallengeAccepted, ChallengeSubmission, FinishChallenge
from shared.schemas.clarification import ClarificationAnswer, ClarificationQuestion
from shared.schemas.common import Identifier
from shared.schemas.critic import EvaluationContext
from shared.schemas.discovery import (
    DiscoverAccepted,
    DiscoverSubmission,
    DiscoveryApproval,
)
from shared.schemas.drift import OperatorReports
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
    TraceAppend,
    Transition,
    UserRef,
)
from shared.schemas.replay import ReplayAvailability, ReplayState
from shared.schemas.runs import RunState, TraceList, TraceRecord, Workflow
from shared.schemas.verdict import Verdict

_ERRORS = {code: {"model": ErrorEnvelope} for code in (401, 403, 404, 409, 422)}


def build_router(container: ProfileContainer) -> APIRouter:
    guard = require_internal_token(container.settings.internal_token.get_secret_value())
    router = APIRouter(prefix="/internal", dependencies=[Depends(guard)], responses=_ERRORS)  # type: ignore[arg-type]
    runs = container.runs
    ops = AgenticOpsReads(runs)

    @router.get("/users/{user_id}/agenticops/reports", response_model=OperatorReports)
    def evaluation_reports(user_id: Identifier) -> OperatorReports:
        if user_id not in container.settings.evaluation_operator_ids:
            raise ApiError(403, "forbidden")
        directory = container.settings.evaluation_reports_dir
        return read_reports(directory) if directory else OperatorReports()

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

    @router.post("/auth/session", response_model=BrowserSession)
    def browser_session(body: TokenCheck) -> BrowserSession:
        return container.accounts.browser_session(body.token)

    @router.post("/auth/revoke", response_model=Ack)
    def revoke(body: TokenCheck) -> Ack:
        container.accounts.revoke(body.token)
        return Ack(ok=True)

    @router.get("/users/{user_id}/onboarding", response_model=OnboardingState)
    def onboarding(user_id: Identifier) -> OnboardingState:
        draft = container.drafts.draft(user_id)
        return OnboardingState(
            profile_complete=container.drafts.get(user_id) is not None, draft=draft
        )

    @router.put("/users/{user_id}/onboarding", response_model=OnboardingDraft)
    def save_onboarding(user_id: Identifier, body: OnboardingDraft) -> OnboardingDraft:
        return container.drafts.save_draft(user_id, body)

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

    @router.get("/users/{user_id}/runs", response_model=RunPage)
    def user_runs(
        user_id: Identifier,
        limit: Annotated[int, Query(ge=1, le=50)] = 20,
        offset: Annotated[int, Query(ge=0, le=10000)] = 0,
    ) -> RunPage:
        return ops.list_runs(user_id, limit, offset)

    @router.get("/users/{user_id}/runs/{run_id}/trace", response_model=TracePage)
    def user_trace(
        user_id: Identifier,
        run_id: Identifier,
        after: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=200)] = 100,
    ) -> TracePage:
        return ops.trace(user_id, run_id, after, limit)

    @router.get("/users/{user_id}/runs/{run_id}/metrics", response_model=RunMetrics)
    def user_run_metrics(user_id: Identifier, run_id: Identifier) -> RunMetrics:
        return ops.metrics(user_id, run_id)

    @router.get("/users/{user_id}/metrics", response_model=OperationalMetrics)
    def user_metrics(
        user_id: Identifier, limit: Annotated[int, Query(ge=1, le=50)] = 20
    ) -> OperationalMetrics:
        return ops.recent_metrics(user_id, limit)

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

    @router.post("/users/{user_id}/runs/{run_id}/clarification", response_model=Ack)
    def answer_clarification(
        user_id: Identifier, run_id: Identifier, body: ClarificationAnswer
    ) -> Ack:
        container.reads.authorize_run(user_id, run_id)
        if not runs.answer_clarification(run_id, user_id, body.answer):
            raise ClarificationNotPending
        return Ack(ok=True)

    @router.get("/users/{user_id}/runs/{run_id}/traces", response_model=TraceList)
    def traces(user_id: Identifier, run_id: Identifier) -> TraceList:
        container.reads.authorize_run(user_id, run_id)
        return TraceList(
            items=[
                record
                if record.operation
                else record.model_copy(update={"input": None, "output": None, "error": None})
                for record in runs.traces(run_id)
            ]
        )

    @router.get("/users/{user_id}/runs/{run_id}", response_model=RunView)
    def run_view(user_id: Identifier, run_id: Identifier) -> RunView:
        return container.reads.run_view(user_id, run_id)

    @router.get("/users/{user_id}/runs/{run_id}/replay", response_model=ReplayAvailability)
    def replay_availability(user_id: Identifier, run_id: Identifier) -> ReplayAvailability:
        run = container.reads.authorize_run(user_id, run_id)
        expires = runs.replay_expiry(user_id, run_id)
        state: ReplayState
        if expires is not None:
            state = "ready" if expires > utc_now() else "expired"
        else:
            state = "unsupported" if run.status in TERMINAL_STATES else "incomplete"
        return ReplayAvailability(run_id=run_id, state=state, expires_at=expires)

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

    @router.get(
        "/users/{user_id}/runs/{run_id}/evaluations/{idea_id}", response_model=EvaluationDetail
    )
    def owned_evaluation(
        user_id: Identifier, run_id: Identifier, idea_id: Identifier
    ) -> EvaluationDetail:
        return container.reads.evaluation_detail(user_id, run_id, idea_id)

    @router.get("/users/{user_id}/runs/{run_id}/telemetry", response_model=RunTelemetry)
    def telemetry(
        user_id: Identifier, run_id: Identifier, after: Annotated[int, Query(ge=0)] = 0
    ) -> RunTelemetry:
        return RunTelemetry(
            trace=ops.trace(user_id, run_id, after, 100),
            usage=ops.metrics(user_id, run_id).metrics.usage,
            budget=runs.budget(user_id, run_id),
        )

    @router.get("/users/{user_id}/runs/{run_id}/approval", response_model=ApprovalRead)
    def run_approval(user_id: Identifier, run_id: Identifier) -> ApprovalRead:
        return ApprovalRead(approval=runs.approval_for(run_id, user_id))

    @router.post(
        "/users/{user_id}/runs/{run_id}/approval/{approval_id}", response_model=ApprovalView
    )
    def decide_approval(
        user_id: Identifier,
        run_id: Identifier,
        approval_id: Identifier,
        body: ApprovalDecision,
    ) -> ApprovalView:
        return runs.decide_approval(run_id, user_id, approval_id, body)

    @router.post("/runs/{run_id}/claim", response_model=RunClaim)
    def claim_run(run_id: Identifier, body: StartRun) -> RunClaim:
        return runs.claim_run(run_id, body)

    @router.post("/runs/{run_id}/reserve", response_model=Ack)
    def reserve_budget(run_id: Identifier, body: UnitsBudget) -> Ack:
        return Ack(ok=runs.reserve_budget(run_id, body))

    @router.post("/runs/{run_id}/approval", response_model=Ack)
    def request_approval(run_id: Identifier, body: PauseApproval) -> Ack:
        return Ack(ok=runs.request_approval(run_id, body))

    @router.post("/approvals/recover", response_model=ApprovalRecovery)
    def recover_approvals() -> ApprovalRecovery:
        return ApprovalRecovery(run_ids=runs.recover_approvals())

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

    @router.post("/runs/{run_id}/clarification", response_model=Ack)
    def request_clarification(run_id: Identifier, body: ClarificationQuestion) -> Ack:
        return Ack(ok=runs.request_clarification(run_id, body.question))

    @router.post("/runs/{run_id}/transition", response_model=Ack)
    def transition(run_id: Identifier, body: Transition) -> Ack:
        # Terminal states carry a result, so they are reachable only through succeed or fail.
        if body.target not in {
            RunState.RUNNING,
            RunState.WAITING_FOR_ANSWER,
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
        return Ack(
            ok=runs.finish_succeeded(
                run_id, verdict, body.message, body.replay, evaluation=body.evaluation
            )
        )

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

    @router.post(
        "/runs/{run_id}/traces", response_model=TraceAppend, response_model_exclude_none=True
    )
    def append_trace(
        run_id: Identifier, body: TraceRecord, return_step: bool = False
    ) -> TraceAppend:
        if body.run_id != run_id:
            raise NotFound
        try:
            stored = runs.append_trace(body)
        except InvalidTraceParent:
            raise ApiError(422, "invalid_request") from None
        return TraceAppend(
            ok=stored is not None,
            step_id=stored.step_id if return_step and stored is not None else None,
        )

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
