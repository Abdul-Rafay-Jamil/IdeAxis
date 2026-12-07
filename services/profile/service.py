"""M2 service layer: accounts, profiles, idea submission and ownership-checked reads."""

import hashlib
import uuid
from base64 import urlsafe_b64decode
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from services.profile.repositories import (
    DuplicateEmail,
    IdeaRepository,
    ProfileRepository,
    RunRepository,
    TokenRevocations,
    UserRecord,
    UserRepository,
    utc_now,
)
from services.profile.security import PasswordHasher, TokenService
from shared.errors import (
    EmailTaken,
    IdempotencyConflict,
    InvalidCredentials,
    NotFound,
    ProfileRequired,
    Unauthenticated,
)
from shared.schemas.api import (
    BrowserSession,
    EvaluationDetail,
    IdeaList,
    IdeaSummary,
    IdeaVersionList,
    IdeaVersionView,
    ProfileInput,
    RunView,
    ValidateRequest,
)
from shared.schemas.challenge import ClaimChallenge
from shared.schemas.discovery import DiscoverRequest
from shared.schemas.ideas import IdeaVersion, StudentProfile
from shared.schemas.internal import RunRecord
from shared.schemas.runs import ProgressEvent, RunState, RunStatus, Workflow
from shared.schemas.verdict import Verdict
from shared.scoring_kind import describe_scoring, scoring_kind

MOCK_NOTICE = (
    "Evidence and scores for this run come from deterministic mock fixtures. "
    "They are not real market research."
)
LIVE_EVIDENCE = (
    "Evidence for this run is real public data retrieved from the IdeAxis knowledge base."
)
# Real evidence with the mock scorers (a deployment without M9/M10).
LIVE_NOTICE = (
    f"{LIVE_EVIDENCE} The dimension scores still come from mock scorers, so the verdict "
    "demonstrates the workflow and is not a real judgement of the idea."
)
MODEL_PENDING = (
    f"{LIVE_EVIDENCE} The dimension scores come from the M9 scoring agents and the M10 model; "
    "which model produced them is shown once the run has scores."
)
MODEL_CAVEAT = (
    "Only the deterministic verdict engine decides the verdict. Model scores are advice whose "
    "accuracy is still being evaluated."
)


def notice_for(mode: str, scoring_mode: str = "mock", verdict: Verdict | None = None) -> str:
    """The run's provenance label. Scored runs are labelled from the model tags they carry."""
    if mode == "mock":
        return MOCK_NOTICE
    if verdict is not None:
        tags = [score.model for score in verdict.scores]
        if tags and all(scoring_kind(tag) == "mock" for tag in tags):
            return LIVE_NOTICE
        return f"{LIVE_EVIDENCE} {describe_scoring(tags)} {MODEL_CAVEAT}"
    return LIVE_NOTICE if scoring_mode == "mock" else MODEL_PENDING


IdFactory = Callable[[str], str]


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


class AccountService:
    def __init__(
        self,
        users: UserRepository,
        hasher: PasswordHasher,
        tokens: TokenService,
        id_factory: IdFactory = new_id,
        *,
        revocations: TokenRevocations | None = None,
    ) -> None:
        self._users = users
        self._hasher = hasher
        self._tokens = tokens
        self._new_id = id_factory
        self._revocations = revocations

    def register(self, email: str, password: str) -> UserRecord:
        if self._users.get_by_email(email) is not None:
            raise EmailTaken
        try:
            return self._users.create(self._new_id("u"), email, self._hasher.hash(password))
        except DuplicateEmail as exc:
            raise EmailTaken from exc

    def login(self, email: str, password: str) -> tuple[str, int]:
        user = self._users.get_by_email(email)
        if user is None:
            self._hasher.verify_missing(password)
            raise InvalidCredentials
        if not self._hasher.verify(user.password_hash, password):
            raise InvalidCredentials
        return self._tokens.issue(user.id), self._tokens.ttl_seconds

    def authenticate(self, token: str) -> str:
        user, _ = self._identity(token)
        return user.id

    def browser_session(self, token: str) -> BrowserSession:
        user, expiry = self._identity(token)
        return BrowserSession(
            email=user.email, expires_in=max(1, int((expiry - utc_now()).total_seconds()))
        )

    def revoke(self, token: str) -> None:
        identity = self._tokens.identity(token)
        if identity is not None and self._revocations is not None:
            self._revocations.add(self._digest(token), identity[1])

    def _identity(self, token: str) -> tuple[UserRecord, datetime]:
        identity = self._tokens.identity(token)
        if identity is None:
            raise Unauthenticated
        user = self._users.get(identity[0])
        if user is None or (
            self._revocations is not None and self._revocations.contains(self._digest(token))
        ):
            raise Unauthenticated
        return user, identity[1]

    @staticmethod
    def _digest(token: str) -> str:
        # Use the verified signature bytes so equivalent base64 encodings share revocation.
        signature = token.rsplit(".", 1)[1]
        padded_signature = signature + "=" * (-len(signature) % 4)
        return hashlib.sha256(urlsafe_b64decode(padded_signature)).hexdigest()


class ProfileService:
    def __init__(self, profiles: ProfileRepository) -> None:
        self._profiles = profiles

    def get(self, user_id: str) -> StudentProfile:
        profile = self._profiles.get(user_id)
        if profile is None:
            raise NotFound
        return profile

    def put(self, user_id: str, data: ProfileInput) -> StudentProfile:
        return self._profiles.upsert(user_id, data)


@dataclass(frozen=True)
class Submission:
    run: RunRecord
    version: IdeaVersion | None
    created: bool


class ValidationService:
    """Creates ideas, idea versions and queued runs on behalf of an authenticated user."""

    def __init__(
        self,
        profiles: ProfileRepository,
        ideas: IdeaRepository,
        runs: RunRepository,
        evidence_mode: str,
        id_factory: IdFactory = new_id,
        *,
        scoring_mode: str = "mock",
    ) -> None:
        self._profiles = profiles
        self._ideas = ideas
        self._runs = runs
        self._evidence_mode = evidence_mode
        self._scoring_mode = scoring_mode
        self._new_id = id_factory

    def submit(
        self, user_id: str, request: ValidateRequest, idempotency_key: str | None
    ) -> Submission:
        fingerprint = hashlib.sha256(
            f"{request.idea_id or ''}{request.idea_text}".encode()
        ).hexdigest()
        if idempotency_key is not None:
            existing = self._runs.find_by_key(user_id, idempotency_key)
            if existing is not None:
                if existing.request_fingerprint != fingerprint:
                    raise IdempotencyConflict
                return Submission(existing, None, False)
        profile = self._profiles.get(user_id)
        if profile is None:
            raise ProfileRequired
        if request.idea_id is None:
            title = request.title or request.idea_text[:80]
            _, version = self._ideas.create(user_id, self._new_id("idea"), title, request.idea_text)
        else:
            added = self._ideas.add_version(user_id, request.idea_id, request.idea_text)
            if added is None:
                raise NotFound
            version = added
        run, created = self._runs.create(
            self._new_id("run"),
            user_id,
            version.idea_id,
            version.version,
            profile,
            self._evidence_mode,
            idempotency_key,
            fingerprint,
            "Run queued. " + notice_for(self._evidence_mode, self._scoring_mode),
        )
        return Submission(run, version, created)

    def discover(
        self, user_id: str, request: DiscoverRequest, idempotency_key: str | None
    ) -> RunRecord:
        profile = self._profiles.get(user_id)
        if profile is None:
            raise ProfileRequired
        fingerprint = hashlib.sha256(("discover:" + request.model_dump_json()).encode()).hexdigest()
        run, _ = self._runs.create(
            self._new_id("run"),
            user_id,
            None,
            None,
            profile,
            "live",
            idempotency_key,
            fingerprint,
            "Discovery queued.",
            discover=request,
        )
        if run.request_fingerprint != fingerprint:
            raise IdempotencyConflict
        return run

    def challenge(
        self,
        user_id: str,
        idea_id: str,
        request: ClaimChallenge,
        key: str | None,
    ) -> RunRecord:
        fingerprint = hashlib.sha256(
            f"challenge:{idea_id}:{request.model_dump_json()}".encode()
        ).hexdigest()
        if key is not None:
            existing = self._runs.find_by_key(user_id, key)
            if existing is not None:
                if existing.request_fingerprint != fingerprint:
                    raise IdempotencyConflict
                return existing
        base = self._runs.challenge_base(user_id, idea_id, request)
        run, _ = self._runs.create(
            self._new_id("run"),
            user_id,
            idea_id,
            request.version,
            base.baseline.profile,
            "live",
            key,
            fingerprint,
            "Claim challenge queued.",
            challenge=request,
        )
        if run.request_fingerprint != fingerprint:
            raise IdempotencyConflict
        return run


class ReadService:
    """Ownership-checked reads. Other users' resources are reported as not found."""

    def __init__(
        self, ideas: IdeaRepository, runs: RunRepository, *, scoring_mode: str = "mock"
    ) -> None:
        self._ideas = ideas
        self._runs = runs
        self._scoring_mode = scoring_mode

    def run_view(self, user_id: str, run_id: str) -> RunView:
        record = self._runs.get(run_id, user_id)
        if record is None:
            raise NotFound
        challenge = (
            self._runs.challenge_result(run_id)
            if record.workflow == Workflow.CHALLENGE and record.status == RunState.SUCCEEDED
            else None
        )
        verdict = (
            self._runs.verdict(run_id)
            if record.workflow == Workflow.VALIDATE and record.status == RunState.SUCCEEDED
            else challenge.verdict
            if challenge
            else None
        )
        context = self._runs.evaluation(run_id, verdict.idea_id) if verdict else None
        discovery = (
            self._runs.discovery(run_id)
            if record.workflow == Workflow.DISCOVER and record.status == RunState.SUCCEEDED
            else None
        )
        status = RunStatus(
            run_id=record.id,
            workflow=record.workflow,
            ranked_ideas=discovery.ranked_ideas if discovery else None,
            status=record.status,
            updated_at=record.updated_at,
            cost_usd=record.cost_usd,
            verdict=verdict,
            error=record.error,
        )
        mode: Literal["mock", "live"] = "mock" if record.evidence_mode == "mock" else "live"
        return RunView(
            **status.model_dump(exclude={"verdict"}),
            verdict=verdict,
            idea_id=record.idea_id,
            idea_version=record.idea_version,
            profile_version=record.profile_version,
            evidence_mode=mode,
            notice=notice_for(mode, self._scoring_mode, verdict)
            if record.workflow == Workflow.VALIDATE
            else None,
            clarification_question=record.clarification_question
            if record.status == RunState.WAITING_FOR_ANSWER
            else None,
            discovery=discovery,
            challenge=challenge,
            reviews=context.reviews if context else [],
        )

    def authorize_run(self, user_id: str, run_id: str) -> RunRecord:
        record = self._runs.get(run_id, user_id)
        if record is None:
            raise NotFound
        return record

    def run_status(self, run_id: str) -> RunState | None:
        record = self._runs.get(run_id)
        return record.status if record else None

    def events_after(self, run_id: str, after: int) -> list[ProgressEvent]:
        return self._runs.events_after(run_id, after)

    def ideas(self, user_id: str) -> IdeaList:
        return IdeaList(
            items=[
                IdeaSummary(
                    idea=item.idea,
                    latest_version=item.latest_version,
                    created_at=item.created_at,
                    updated_at=item.updated_at,
                    latest_decision=item.latest_decision,
                )
                for item in self._ideas.list_for_user(user_id)
            ]
        )

    def versions(self, user_id: str, idea_id: str) -> IdeaVersionList:
        found = self._ideas.versions(user_id, idea_id)
        if found is None:
            raise NotFound
        idea, listings = found
        return IdeaVersionList(
            idea=idea,
            versions=[
                IdeaVersionView(
                    version=item.version,
                    run_id=item.run_id,
                    verdict=item.verdict,
                    reviews=list(item.reviews),
                )
                for item in listings
            ],
        )

    def evaluation_detail(self, user_id: str, run_id: str, idea_id: str) -> EvaluationDetail:
        run = self._runs.get(run_id, user_id)
        if run is None or run.status != RunState.SUCCEEDED:
            raise NotFound
        verdict = self._runs.idea_verdict(run_id, idea_id)
        owned = self._ideas.versions(user_id, idea_id)
        if verdict is None or owned is None:
            raise NotFound
        idea, versions = owned
        version = next((item for item in versions if item.version.version == verdict.version), None)
        if version is None:
            raise NotFound
        context = self._runs.evaluation(run_id, idea_id)
        evidence = context.baseline.evidence if context else []
        challenge = (
            self._runs.challenge_result(run_id) if run.workflow == Workflow.CHALLENGE else None
        )
        prior = (
            self._runs.evaluation(challenge.request.base_run_id, idea_id)
            if challenge and challenge.rerun_dimensions
            else None
        )
        retained = {item.evidence_id for item in evidence}
        return EvaluationDetail(
            idea=idea,
            version=version.version,
            verdict=verdict,
            evidence=evidence,
            withdrawn_evidence=(
                [item for item in prior.baseline.evidence if item.evidence_id not in retained]
                if prior
                else []
            ),
            reviews=context.reviews if context else [],
            challenge_available=(
                context is not None
                and run.evidence_mode == "live"
                and versions[-1] is version
                and version.run_id == run_id
            ),
        )
