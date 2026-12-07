"""Public M1 routes. Handlers authenticate, rate-limit and forward to M2 and M3."""

import asyncio
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from services.gateway.container import Container
from shared.errors import Unauthenticated
from shared.http import ApiError, ErrorEnvelope
from shared.run_states import is_terminal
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
    ValidateAccepted,
    ValidateRequest,
)
from shared.schemas.approvals import ApprovalDecision, ApprovalRead, ApprovalView
from shared.schemas.challenge import ChallengeAccepted, ClaimChallenge
from shared.schemas.clarification import ClarificationAnswer
from shared.schemas.common import Identifier
from shared.schemas.discovery import DiscoverAccepted, DiscoverRequest, DiscoveryApproval
from shared.schemas.drift import OperatorReports
from shared.schemas.ideas import StudentProfile
from shared.schemas.replay import ReplayAvailability
from shared.schemas.runs import RunState, TraceList
from shared.schemas.verdict_analysis import WhatIfResult

KEEPALIVE_SECONDS = 15.0
SESSION_COOKIE = "__Host-ideaxis-session"
IdempotencyKey = Annotated[
    str | None,
    Header(alias="Idempotency-Key", pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,127}$"),
]

_ERRORS: dict[int | str, dict[str, Any]] = {
    code: {"model": ErrorEnvelope} for code in (401, 403, 404, 409, 422, 429, 503)
}


def build_router(container: Container) -> APIRouter:
    router = APIRouter(responses=_ERRORS)
    settings = container.settings
    profile = container.profile
    bearer = HTTPBearer(auto_error=False)

    def limit(bucket: str, subject: str, per_minute: int) -> None:
        if not profile.allow(bucket, subject, per_minute, 60):
            raise ApiError(429, "rate_limited", {"Retry-After": "60"})

    def limit_by_client(request: Request) -> None:
        # Socket peer address. Behind a proxy this needs trusted forwarded headers (pending).
        host = request.client.host if request.client else "unknown"
        limit("auth", host, settings.auth_rate_limit_per_minute)

    def require_browser_request(request: Request) -> None:
        if (
            request.headers.get("X-IdeAxis-Client") != "browser"
            or request.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin"
        ):
            raise ApiError(403, "forbidden")

    def current_user(
        request: Request,
        response: Response,
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    ) -> str:
        response.headers["Cache-Control"] = "no-store"
        if credentials is not None:
            return profile.authenticate(credentials.credentials)
        token = request.cookies.get(SESSION_COOKIE)
        if token:
            if request.method not in {"GET", "HEAD"}:
                require_browser_request(request)
            return profile.authenticate(token)
        raise ApiError(401, "unauthenticated", {"WWW-Authenticate": "Bearer"})

    User = Annotated[str, Depends(current_user)]

    @router.post(
        "/auth/register",
        status_code=201,
        response_model=RegisterResponse,
        dependencies=[Depends(limit_by_client)],
    )
    def register(body: Credentials) -> RegisterResponse:
        return profile.register(body)

    @router.post(
        "/auth/login", response_model=TokenResponse, dependencies=[Depends(limit_by_client)]
    )
    def login(body: LoginRequest) -> TokenResponse:
        # A second, per-account limit slows credential guessing from many addresses.
        limit("login_account", body.email, settings.login_rate_limit_per_minute)
        return profile.login(body)

    def start_session(
        request: Request, response: Response, email: str, token: TokenResponse
    ) -> BrowserSession:
        previous = request.cookies.get(SESSION_COOKIE)
        if previous:
            profile.revoke(previous)
        response.headers["Cache-Control"] = "no-store"
        response.set_cookie(
            SESSION_COOKIE,
            token.access_token,
            max_age=token.expires_in,
            secure=True,
            httponly=True,
            samesite="strict",
        )
        return BrowserSession(email=email, expires_in=token.expires_in)

    @router.post(
        "/auth/session",
        response_model=BrowserSession,
        dependencies=[Depends(require_browser_request), Depends(limit_by_client)],
    )
    def sign_in(request: Request, response: Response, body: LoginRequest) -> BrowserSession:
        return start_session(request, response, body.email, login(body))

    @router.post(
        "/auth/session/register",
        status_code=201,
        response_model=BrowserSession,
        dependencies=[Depends(require_browser_request), Depends(limit_by_client)],
    )
    def sign_up(request: Request, response: Response, body: Credentials) -> BrowserSession:
        created = profile.register(body)
        return start_session(
            request,
            response,
            created.email,
            profile.login(LoginRequest(email=created.email, password=body.password)),
        )

    @router.get("/auth/session", response_model=BrowserSession | None)
    def session_info(request: Request, response: Response) -> BrowserSession | None:
        response.headers["Cache-Control"] = "no-store"
        token = request.cookies.get(SESSION_COOKIE)
        if token is None:
            return None
        try:
            return profile.browser_session(token)
        except Unauthenticated:
            response.delete_cookie(SESSION_COOKIE, secure=True, httponly=True, samesite="strict")
            return None

    @router.delete(
        "/auth/session", status_code=204, dependencies=[Depends(require_browser_request)]
    )
    def sign_out(request: Request) -> Response:
        token = request.cookies.get(SESSION_COOKIE)
        if token:
            profile.revoke(token)
        response = Response(status_code=204, headers={"Cache-Control": "no-store"})
        response.delete_cookie(SESSION_COOKIE, secure=True, httponly=True, samesite="strict")
        return response

    @router.get("/onboarding", response_model=OnboardingState)
    def onboarding(response: Response, user_id: User) -> OnboardingState:
        response.headers["Cache-Control"] = "no-store"
        return profile.onboarding(user_id)

    @router.put("/onboarding", response_model=OnboardingDraft)
    def save_onboarding(body: OnboardingDraft, user_id: User) -> OnboardingDraft:
        return profile.save_onboarding(user_id, body)

    @router.get("/profile", response_model=StudentProfile)
    def get_profile(user_id: User) -> StudentProfile:
        return profile.get_profile(user_id)

    @router.put("/profile", response_model=StudentProfile)
    def put_profile(body: ProfileInput, user_id: User) -> StudentProfile:
        return profile.put_profile(user_id, body)

    @router.post("/validate", status_code=202, response_model=ValidateAccepted)
    def validate(
        body: ValidateRequest, user_id: User, idempotency_key: IdempotencyKey = None
    ) -> ValidateAccepted:
        limit("validate", user_id, settings.validate_rate_limit_per_minute)
        submission = profile.submit(user_id, body, idempotency_key)
        if submission.created:
            container.orchestrator.submit(submission.run_id)
        return ValidateAccepted(
            run_id=submission.run_id,
            idea_id=submission.idea_id,
            idea_version=submission.idea_version,
            status=submission.status,
            evidence_mode=submission.evidence_mode,
        )

    @router.post("/runs/{run_id}/clarification", status_code=204)
    def answer_clarification(
        run_id: Identifier, body: ClarificationAnswer, user_id: User
    ) -> Response:
        limit("validate", user_id, settings.validate_rate_limit_per_minute)
        profile.answer_clarification(user_id, run_id, body)
        container.orchestrator.submit(run_id)
        return Response(status_code=204)

    @router.get("/runs", response_model=RunPage)
    def list_runs(
        user_id: User,
        limit_count: Annotated[int, Query(alias="limit", ge=1, le=50)] = 20,
        offset: Annotated[int, Query(ge=0, le=10000)] = 0,
    ) -> RunPage:
        limit("agenticops", user_id, settings.events_rate_limit_per_minute)
        return profile.list_runs(user_id, limit_count, offset)

    @router.get("/runs/{run_id}/trace", response_model=TracePage)
    def run_trace(
        run_id: Identifier,
        user_id: User,
        after: Annotated[int, Query(ge=0)] = 0,
        limit_count: Annotated[int, Query(alias="limit", ge=1, le=200)] = 100,
    ) -> TracePage:
        limit("agenticops", user_id, settings.events_rate_limit_per_minute)
        return profile.run_trace(user_id, run_id, after, limit_count)

    @router.get("/runs/{run_id}/replay", response_model=ReplayAvailability)
    def replay_availability(run_id: Identifier, user_id: User) -> ReplayAvailability:
        limit("agenticops", user_id, settings.events_rate_limit_per_minute)
        return profile.replay_availability(user_id, run_id)

    @router.get("/runs/{run_id}/metrics", response_model=RunMetrics)
    def run_metrics(run_id: Identifier, user_id: User) -> RunMetrics:
        limit("agenticops", user_id, settings.events_rate_limit_per_minute)
        return profile.run_metrics(user_id, run_id)

    @router.get("/runs/{run_id}/approval", response_model=ApprovalRead)
    def run_approval(run_id: Identifier, user_id: User) -> ApprovalRead:
        limit("agenticops", user_id, settings.events_rate_limit_per_minute)
        return profile.approval(user_id, run_id)

    @router.post("/runs/{run_id}/approval/{approval_id}", response_model=ApprovalView)
    def decide_approval(
        run_id: Identifier,
        approval_id: Identifier,
        body: ApprovalDecision,
        user_id: User,
    ) -> ApprovalView:
        limit("agenticops", user_id, settings.events_rate_limit_per_minute)
        result = profile.decide_approval(user_id, run_id, approval_id, body)
        if result.status == "expired":
            raise ApiError(409, "approval_conflict")
        if result.status == "approved":
            container.orchestrator.submit(run_id)
        return result

    @router.get("/agenticops/reports", response_model=OperatorReports)
    def evaluation_reports(user_id: User) -> OperatorReports:
        limit("agenticops", user_id, settings.events_rate_limit_per_minute)
        return profile.evaluation_reports(user_id)

    @router.get("/metrics", response_model=OperationalMetrics)
    def recent_metrics(
        user_id: User,
        limit_count: Annotated[int, Query(alias="limit", ge=1, le=50)] = 20,
    ) -> OperationalMetrics:
        limit("agenticops", user_id, settings.events_rate_limit_per_minute)
        return profile.recent_metrics(user_id, limit_count)

    @router.post("/discover", response_model=DiscoverAccepted, status_code=202)
    def discover(
        body: DiscoverRequest,
        user_id: User,
        idempotency_key: IdempotencyKey = None,
    ) -> DiscoverAccepted:
        limit("discover", user_id, settings.validate_rate_limit_per_minute)
        submission = profile.discover(user_id, body, idempotency_key)
        if submission.status == RunState.QUEUED:
            container.orchestrator.submit(submission.run_id)
        return submission

    @router.post("/runs/{run_id}/approve", response_model=DiscoverAccepted)
    def approve(run_id: Identifier, body: DiscoveryApproval, user_id: User) -> DiscoverAccepted:
        limit("discover_approval", user_id, settings.validate_rate_limit_per_minute)
        result = profile.approve(user_id, run_id, body)
        if result.status == RunState.QUEUED:
            container.orchestrator.submit(run_id)
        return result

    @router.get("/runs/{run_id}/traces", response_model=TraceList)
    def traces(run_id: Identifier, user_id: User) -> TraceList:
        limit("traces", user_id, settings.events_rate_limit_per_minute)
        return profile.traces(user_id, run_id)

    @router.get("/runs/{run_id}", response_model=RunView)
    def get_run(run_id: Identifier, user_id: User) -> RunView:
        return profile.run_view(user_id, run_id)

    @router.get("/runs/{run_id}/telemetry", response_model=RunTelemetry)
    def run_telemetry(
        run_id: Identifier, user_id: User, after: Annotated[int, Query(ge=0)] = 0
    ) -> RunTelemetry:
        limit("live_telemetry", user_id, settings.events_rate_limit_per_minute)
        return profile.telemetry(user_id, run_id, after)

    @router.get("/runs/{run_id}/evaluations/{idea_id}", response_model=EvaluationDetail)
    def evaluation_detail(
        run_id: Identifier, idea_id: Identifier, user_id: User
    ) -> EvaluationDetail:
        return profile.evaluation_detail(user_id, run_id, idea_id)

    @router.get("/runs/{run_id}/evaluations/{idea_id}/what-if", response_model=WhatIfResult)
    def what_if(run_id: Identifier, idea_id: Identifier, user_id: User) -> WhatIfResult:
        limit("what_if", user_id, settings.validate_rate_limit_per_minute)
        owned = profile.evaluation_detail(user_id, run_id, idea_id)
        return container.orchestrator.what_if(owned.verdict)

    @router.get(
        "/runs/{run_id}/events",
        response_class=StreamingResponse,
        responses={200: {"content": {"text/event-stream": {}}}},
    )
    def run_events(
        run_id: Identifier,
        user_id: User,
        after: Annotated[int, Query(ge=0)] = 0,
        last_event_id: Annotated[int | None, Header(alias="Last-Event-ID", ge=0)] = None,
    ) -> StreamingResponse:
        limit("events", user_id, settings.events_rate_limit_per_minute)
        profile.run_status(user_id, run_id)  # 404 unless the run belongs to the caller
        start = max(after, last_event_id or 0)
        return StreamingResponse(
            _stream(container, user_id, run_id, start),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @router.get("/ideas", response_model=IdeaList)
    def list_ideas(user_id: User) -> IdeaList:
        return profile.ideas(user_id)

    @router.post("/ideas/{idea_id}/challenge", response_model=ChallengeAccepted, status_code=202)
    def challenge(
        idea_id: Identifier,
        body: ClaimChallenge,
        user_id: User,
        idempotency_key: IdempotencyKey = None,
    ) -> ChallengeAccepted:
        limit("challenge", user_id, settings.validate_rate_limit_per_minute)
        result = profile.challenge(user_id, idea_id, body, idempotency_key)
        if result.status == RunState.QUEUED:
            container.orchestrator.submit(result.run_id)
        return result

    @router.get("/ideas/{idea_id}/versions", response_model=IdeaVersionList)
    def idea_versions(idea_id: Identifier, user_id: User) -> IdeaVersionList:
        return profile.versions(user_id, idea_id)

    return router


async def _stream(
    container: Container, user_id: str, run_id: str, after: int
) -> AsyncIterator[str]:
    """Replay stored events, then follow the run until it is terminal and drained.

    The terminal event is committed with the terminal status, so reading the status before the
    events can never miss it. Upstream errors end the stream; clients reconnect with
    ``Last-Event-ID``.
    """
    settings = container.settings
    profile = container.profile
    last = after
    loop = asyncio.get_running_loop()
    deadline = loop.time() + settings.sse_max_seconds
    quiet_since = loop.time()
    while loop.time() < deadline:
        try:
            status = await asyncio.to_thread(profile.run_status, user_id, run_id)
            events = await asyncio.to_thread(profile.events_after, user_id, run_id, last)
        except Exception:
            return
        for event in events:
            last = event.sequence
            yield f"id: {event.sequence}\nevent: progress\ndata: {event.model_dump_json()}\n\n"
        if events:
            quiet_since = loop.time()
            continue
        if status is None or is_terminal(status):
            return
        if loop.time() - quiet_since >= KEEPALIVE_SECONDS:
            quiet_since = loop.time()
            yield ": keepalive\n\n"
        await asyncio.sleep(settings.sse_poll_seconds)
