"""Clients used by M1 for M2 (accounts, data, shared limits) and M3 (run execution)."""

import logging

from shared.errors import DomainError
from shared.internal_client import InternalClient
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
    ValidateRequest,
)
from shared.schemas.approvals import ApprovalDecision, ApprovalRead, ApprovalView
from shared.schemas.challenge import ChallengeAccepted, ChallengeSubmission, ClaimChallenge
from shared.schemas.clarification import ClarificationAnswer
from shared.schemas.discovery import (
    DiscoverAccepted,
    DiscoverRequest,
    DiscoverSubmission,
    DiscoveryApproval,
)
from shared.schemas.drift import OperatorReports
from shared.schemas.ideas import StudentProfile
from shared.schemas.internal import (
    Ack,
    EventList,
    RateLimitRequest,
    RunStatusView,
    SubmissionView,
    SubmitRequest,
    TokenCheck,
    UserRef,
)
from shared.schemas.replay import ReplayAvailability
from shared.schemas.runs import ProgressEvent, RunState, TraceList
from shared.schemas.verdict import Verdict
from shared.schemas.verdict_analysis import WhatIfResult

logger = logging.getLogger("ideaxis.gateway")


class ProfileClient:
    """Typed calls to the internal API of M2. Errors surface as shared domain errors."""

    def __init__(self, client: InternalClient) -> None:
        self._client = client

    def register(self, body: Credentials) -> RegisterResponse:
        return RegisterResponse.model_validate(
            self._client.call("POST", "/internal/auth/register", body=body)
        )

    def login(self, body: LoginRequest) -> TokenResponse:
        return TokenResponse.model_validate(
            self._client.call("POST", "/internal/auth/login", body=body)
        )

    def authenticate(self, token: str) -> str:
        data = self._client.call(
            "POST", "/internal/auth/authenticate", body=TokenCheck(token=token)
        )
        return UserRef.model_validate(data).user_id

    def browser_session(self, token: str) -> BrowserSession:
        return BrowserSession.model_validate(
            self._client.call("POST", "/internal/auth/session", body=TokenCheck(token=token))
        )

    def revoke(self, token: str) -> None:
        Ack.model_validate(
            self._client.call("POST", "/internal/auth/revoke", body=TokenCheck(token=token))
        )

    def onboarding(self, user_id: str) -> OnboardingState:
        return OnboardingState.model_validate(
            self._client.call("GET", f"/internal/users/{user_id}/onboarding")
        )

    def save_onboarding(self, user_id: str, body: OnboardingDraft) -> OnboardingDraft:
        return OnboardingDraft.model_validate(
            self._client.call("PUT", f"/internal/users/{user_id}/onboarding", body=body)
        )

    def get_profile(self, user_id: str) -> StudentProfile:
        return StudentProfile.model_validate(
            self._client.call("GET", f"/internal/users/{user_id}/profile")
        )

    def put_profile(self, user_id: str, body: ProfileInput) -> StudentProfile:
        return StudentProfile.model_validate(
            self._client.call("PUT", f"/internal/users/{user_id}/profile", body=body)
        )

    def submit(
        self, user_id: str, request: ValidateRequest, idempotency_key: str | None
    ) -> SubmissionView:
        body = SubmitRequest(request=request, idempotency_key=idempotency_key)
        return SubmissionView.model_validate(
            self._client.call("POST", f"/internal/users/{user_id}/submissions", body=body)
        )

    def list_runs(self, user_id: str, limit: int, offset: int) -> RunPage:
        return RunPage.model_validate(
            self._client.call(
                "GET",
                f"/internal/users/{user_id}/runs",
                params={"limit": limit, "offset": offset},
            )
        )

    def run_trace(self, user_id: str, run_id: str, after: int, limit: int) -> TracePage:
        return TracePage.model_validate(
            self._client.call(
                "GET",
                f"/internal/users/{user_id}/runs/{run_id}/trace",
                params={"after": after, "limit": limit},
            )
        )

    def approval(self, user_id: str, run_id: str) -> ApprovalRead:
        return ApprovalRead.model_validate(
            self._client.call(
                "GET",
                f"/internal/users/{user_id}/runs/{run_id}/approval",
            )
        )

    def decide_approval(
        self, user_id: str, run_id: str, approval_id: str, body: ApprovalDecision
    ) -> ApprovalView:
        return ApprovalView.model_validate(
            self._client.call(
                "POST",
                f"/internal/users/{user_id}/runs/{run_id}/approval/{approval_id}",
                body=body,
            )
        )

    def evaluation_reports(self, user_id: str) -> OperatorReports:
        return OperatorReports.model_validate(
            self._client.call("GET", f"/internal/users/{user_id}/agenticops/reports")
        )

    def replay_availability(self, user_id: str, run_id: str) -> ReplayAvailability:
        return ReplayAvailability.model_validate(
            self._client.call(
                "GET",
                f"/internal/users/{user_id}/runs/{run_id}/replay",
            )
        )

    def run_metrics(self, user_id: str, run_id: str) -> RunMetrics:
        return RunMetrics.model_validate(
            self._client.call(
                "GET",
                f"/internal/users/{user_id}/runs/{run_id}/metrics",
            )
        )

    def recent_metrics(self, user_id: str, limit: int) -> OperationalMetrics:
        return OperationalMetrics.model_validate(
            self._client.call(
                "GET",
                f"/internal/users/{user_id}/metrics",
                params={"limit": limit},
            )
        )

    def discover(
        self,
        user_id: str,
        body: DiscoverRequest,
        key: str | None,
    ) -> DiscoverAccepted:
        return DiscoverAccepted.model_validate(
            self._client.call(
                "POST",
                f"/internal/users/{user_id}/discoveries",
                body=DiscoverSubmission(request=body, idempotency_key=key),
            )
        )

    def approve(
        self,
        user_id: str,
        run_id: str,
        body: DiscoveryApproval,
    ) -> DiscoverAccepted:
        return DiscoverAccepted.model_validate(
            self._client.call(
                "POST",
                f"/internal/users/{user_id}/runs/{run_id}/approval",
                body=body,
            )
        )

    def challenge(
        self,
        user_id: str,
        idea_id: str,
        body: ClaimChallenge,
        key: str | None,
    ) -> ChallengeAccepted:
        return ChallengeAccepted.model_validate(
            self._client.call(
                "POST",
                f"/internal/users/{user_id}/ideas/{idea_id}/challenge",
                body=ChallengeSubmission(request=body, idempotency_key=key),
            )
        )

    def traces(self, user_id: str, run_id: str) -> TraceList:
        return TraceList.model_validate(
            self._client.call(
                "GET",
                f"/internal/users/{user_id}/runs/{run_id}/traces",
            )
        )

    def answer_clarification(self, owner: str, run_id: str, body: ClarificationAnswer) -> None:
        self._client.call("POST", f"/internal/users/{owner}/runs/{run_id}/clarification", body=body)

    def run_view(self, user_id: str, run_id: str) -> RunView:
        return RunView.model_validate(
            self._client.call("GET", f"/internal/users/{user_id}/runs/{run_id}")
        )

    def evaluation_detail(self, user_id: str, run_id: str, idea_id: str) -> EvaluationDetail:
        return EvaluationDetail.model_validate(
            self._client.call(
                "GET", f"/internal/users/{user_id}/runs/{run_id}/evaluations/{idea_id}"
            )
        )

    def telemetry(self, user_id: str, run_id: str, after: int) -> RunTelemetry:
        return RunTelemetry.model_validate(
            self._client.call(
                "GET", f"/internal/users/{user_id}/runs/{run_id}/telemetry", params={"after": after}
            )
        )

    def run_status(self, user_id: str, run_id: str) -> RunState | None:
        data = self._client.call("GET", f"/internal/users/{user_id}/runs/{run_id}/status")
        return RunStatusView.model_validate(data).status

    def events_after(self, user_id: str, run_id: str, after: int) -> list[ProgressEvent]:
        data = self._client.call(
            "GET", f"/internal/users/{user_id}/runs/{run_id}/events", params={"after": after}
        )
        return EventList.model_validate(data).events

    def ideas(self, user_id: str) -> IdeaList:
        return IdeaList.model_validate(self._client.call("GET", f"/internal/users/{user_id}/ideas"))

    def versions(self, user_id: str, idea_id: str) -> IdeaVersionList:
        return IdeaVersionList.model_validate(
            self._client.call("GET", f"/internal/users/{user_id}/ideas/{idea_id}/versions")
        )

    def allow(self, bucket: str, subject: str, limit: int, window_seconds: int) -> bool:
        body = RateLimitRequest(
            bucket=bucket, subject=subject, limit=limit, window_seconds=window_seconds
        )
        return Ack.model_validate(self._client.call("POST", "/internal/ratelimit", body=body)).ok

    def ready(self) -> bool:
        return self._client.ready()


class OrchestratorClient:
    """Starts execution of a stored run. A failed hand-off is recovered by the M3 sweep."""

    def __init__(self, client: InternalClient) -> None:
        self._client = client

    def submit(self, run_id: str) -> None:
        try:
            self._client.call("POST", f"/internal/runs/{run_id}/execute")
        except DomainError:
            logger.warning("orchestrator_handoff_failed", extra={"fields": {"run_id": run_id}})

    def ready(self) -> bool:
        return self._client.ready()

    def what_if(self, verdict: Verdict) -> WhatIfResult:
        return WhatIfResult.model_validate(
            self._client.call("POST", "/internal/what-if", body=verdict)
        )
