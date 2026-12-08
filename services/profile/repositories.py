"""Repository ports and their SQLAlchemy implementations (PostgreSQL in production).

Every user-facing query filters by ``user_id`` so ownership is enforced in the data layer.
Methods without a user argument are internal (orchestrator) operations.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

from sqlalchemy import and_, delete, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from services.profile.models import (
    IdeaRow,
    IdeaVersionRow,
    ProfileRow,
    ReplayRow,
    RevokedTokenRow,
    RunControlRow,
    RunEventRow,
    RunRow,
    TraceRow,
    UserRow,
    VerdictRow,
)
from services.profile.replays import record_replay
from shared.errors import (
    ApprovalConflict,
    ChallengeConflict,
    ChallengeUnavailable,
    IdeaVersionConflict,
    NotFound,
)
from shared.run_states import sources_for
from shared.schemas.api import OnboardingDraft, ProfileInput, ValidateRequest
from shared.schemas.approvals import (
    ApprovalDecision,
    ApprovalView,
    BudgetRead,
    PauseApproval,
    RunClaim,
    StartRun,
    UnitsBudget,
)
from shared.schemas.challenge import ChallengeResult, ClaimChallenge, FinishChallenge
from shared.schemas.critic import EvaluationContext, ReviewResponse
from shared.schemas.discovery import DiscoverRequest, DiscoveryResult
from shared.schemas.ideas import Compute, Goal, Idea, IdeaOrigin, IdeaVersion, StudentProfile
from shared.schemas.internal import FinishDiscovery, RunRecord
from shared.schemas.replay import ReplayInputs
from shared.schemas.runs import (
    ProgressEvent,
    ProgressKind,
    RunState,
    TraceKind,
    TraceModule,
    TraceOutcome,
    TraceRecord,
    Workflow,
)
from shared.schemas.verdict import Decision, Verdict

Clock = Callable[[], datetime]


def utc_now() -> datetime:
    return datetime.now(UTC)


class InvalidTraceParent(ValueError):
    """A structured trace referenced a step outside its trace."""


@dataclass(frozen=True)
class UserRecord:
    id: str
    email: str
    password_hash: str
    created_at: datetime


@dataclass(frozen=True)
class IdeaListing:
    idea: Idea
    latest_version: int
    created_at: datetime
    latest_decision: Decision | None
    updated_at: datetime


@dataclass(frozen=True)
class VersionListing:
    version: IdeaVersion
    run_id: str | None
    verdict: Verdict | None
    reviews: tuple[ReviewResponse, ...] = ()


class DuplicateEmail(Exception):
    pass


class UserRepository(Protocol):
    def create(self, user_id: str, email: str, password_hash: str) -> UserRecord: ...
    def get_by_email(self, email: str) -> UserRecord | None: ...
    def get(self, user_id: str) -> UserRecord | None: ...


class TokenRevocations(Protocol):
    def contains(self, digest: str) -> bool: ...
    def add(self, digest: str, expires_at: datetime) -> None: ...


class ProfileRepository(Protocol):
    def get(self, user_id: str) -> StudentProfile | None: ...
    def upsert(self, user_id: str, data: ProfileInput) -> StudentProfile: ...


class IdeaRepository(Protocol):
    def create(
        self, user_id: str, idea_id: str, title: str, text: str
    ) -> tuple[Idea, IdeaVersion]: ...
    def add_version(self, user_id: str, idea_id: str, text: str) -> IdeaVersion | None: ...
    def list_for_user(self, user_id: str) -> list[IdeaListing]: ...
    def versions(self, user_id: str, idea_id: str) -> tuple[Idea, list[VersionListing]] | None: ...
    def version_text(self, idea_id: str, version: int) -> str | None: ...


class RunRepository(Protocol):
    def create(
        self,
        run_id: str,
        user_id: str,
        idea_id: str | None,
        idea_version: int | None,
        profile: StudentProfile,
        evidence_mode: str,
        idempotency_key: str | None,
        fingerprint: str | None,
        notice: str,
        *,
        discover: DiscoverRequest | None = None,
        challenge: ClaimChallenge | None = None,
        validation: ValidateRequest | None = None,
    ) -> tuple[RunRecord, bool]: ...
    def get(self, run_id: str, user_id: str | None = None) -> RunRecord | None: ...
    def find_by_key(self, user_id: str, key: str) -> RunRecord | None: ...
    def stale(self, states: list[RunState], older_than: datetime) -> list[RunRecord]: ...
    def transition(self, run_id: str, target: RunState, message: str) -> bool: ...
    def request_clarification(self, run_id: str, question: str) -> bool: ...
    def answer_clarification(self, run_id: str, user_id: str, answer: str) -> bool: ...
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
    def add_cost(self, run_id: str, cost_usd: float) -> None: ...
    def append_event(
        self,
        run_id: str,
        kind: ProgressKind,
        message: str,
        *,
        agent: str | None = None,
        tool: str | None = None,
        cost_usd: float | None = None,
    ) -> ProgressEvent | None: ...
    def events_after(self, run_id: str, after: int, limit: int = 200) -> list[ProgressEvent]: ...
    def append_trace(self, record: TraceRecord) -> TraceRecord | None: ...
    def list_for_user(self, user_id: str, limit: int, offset: int) -> list[RunRecord]: ...
    def traces(
        self, run_id: str, *, after: int = 0, limit: int | None = None
    ) -> list[TraceRecord]: ...
    def traces_for_runs(self, run_ids: list[str]) -> list[TraceRecord]: ...
    def verdict(self, run_id: str) -> Verdict | None: ...
    def discovery(self, run_id: str) -> DiscoveryResult | None: ...
    def challenge_result(self, run_id: str) -> ChallengeResult | None: ...
    def evaluation(self, run_id: str, idea_id: str) -> EvaluationContext | None: ...
    def idea_verdict(self, run_id: str, idea_id: str) -> Verdict | None: ...
    def challenge_base(
        self, user_id: str, idea_id: str, request: ClaimChallenge
    ) -> EvaluationContext: ...


class SqlUserRepository:
    def __init__(self, sessions: sessionmaker[Session], clock: Clock = utc_now) -> None:
        self._sessions = sessions
        self._clock = clock

    def create(self, user_id: str, email: str, password_hash: str) -> UserRecord:
        row = UserRow(
            id=user_id, email=email, password_hash=password_hash, created_at=self._clock()
        )
        try:
            with self._sessions.begin() as session:
                session.add(row)
        except IntegrityError as exc:
            raise DuplicateEmail from exc
        return _user(row)

    def get_by_email(self, email: str) -> UserRecord | None:
        with self._sessions() as session:
            row = session.scalar(select(UserRow).where(UserRow.email == email))
            return _user(row) if row else None

    def get(self, user_id: str) -> UserRecord | None:
        with self._sessions() as session:
            row = session.get(UserRow, user_id)
            return _user(row) if row else None


class SqlTokenRevocations:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def contains(self, digest: str) -> bool:
        with self._sessions() as session:
            return session.get(RevokedTokenRow, digest) is not None

    def add(self, digest: str, expires_at: datetime) -> None:
        try:
            with self._sessions.begin() as session:
                session.execute(
                    delete(RevokedTokenRow).where(RevokedTokenRow.expires_at <= utc_now())
                )
                if session.get(RevokedTokenRow, digest) is None:
                    session.add(RevokedTokenRow(digest=digest, expires_at=expires_at))
        except IntegrityError:
            if not self.contains(digest):
                raise


class SqlProfileRepository:
    def __init__(self, sessions: sessionmaker[Session], clock: Clock = utc_now) -> None:
        self._sessions = sessions
        self._clock = clock

    def get(self, user_id: str) -> StudentProfile | None:
        with self._sessions() as session:
            row = session.get(ProfileRow, user_id)
            return _profile(row) if row else None

    def draft(self, user_id: str) -> OnboardingDraft | None:
        with self._sessions() as session:
            user = session.get(UserRow, user_id)
            if user is None:
                raise NotFound
            return (
                OnboardingDraft.model_validate(user.onboarding_draft)
                if user.onboarding_draft is not None
                else None
            )

    def save_draft(self, user_id: str, draft: OnboardingDraft) -> OnboardingDraft:
        with self._sessions.begin() as session:
            user = session.get(UserRow, user_id, with_for_update=True)
            if user is None:
                raise NotFound
            if session.get(ProfileRow, user_id) is None:
                user.onboarding_draft = draft.model_dump(mode="json")
        return draft

    def upsert(self, user_id: str, data: ProfileInput) -> StudentProfile:
        """Create the profile, or bump its version only when the content actually changed."""
        for attempt in range(2):
            try:
                with self._sessions.begin() as session:
                    user = session.get(UserRow, user_id, with_for_update=True)
                    row = session.get(ProfileRow, user_id, with_for_update=True)
                    values = data.model_dump(mode="json")
                    if row is None:
                        row = ProfileRow(
                            user_id=user_id, version=1, updated_at=self._clock(), **values
                        )
                        session.add(row)
                    elif _profile_input(row) != data:
                        for key, value in values.items():
                            setattr(row, key, value)
                        row.version += 1
                        row.updated_at = self._clock()
                    if user is not None:
                        user.onboarding_draft = None
                    session.flush()
                    return _profile(row)
            except IntegrityError:
                if attempt:
                    raise
        raise RuntimeError("unreachable")  # pragma: no cover


class SqlIdeaRepository:
    def __init__(self, sessions: sessionmaker[Session], clock: Clock = utc_now) -> None:
        self._sessions = sessions
        self._clock = clock

    def create(self, user_id: str, idea_id: str, title: str, text: str) -> tuple[Idea, IdeaVersion]:
        with self._sessions.begin() as session:
            row = self.create_in(session, user_id, idea_id, title, text, self._clock())
            return Idea(
                id=idea_id, user_id=user_id, title=title, source=IdeaOrigin.OWN
            ), _idea_version(row)

    @staticmethod
    def create_in(
        session: Session, user_id: str, idea_id: str, title: str, text: str, now: datetime
    ) -> IdeaVersionRow:
        session.add(
            IdeaRow(
                id=idea_id,
                user_id=user_id,
                title=title,
                source=IdeaOrigin.OWN,
                latest_version=1,
                created_at=now,
            )
        )
        session.flush()
        row = IdeaVersionRow(idea_id=idea_id, version=1, text=text, created_at=now)
        session.add(row)
        session.flush()
        return row

    def add_version(self, user_id: str, idea_id: str, text: str) -> IdeaVersion | None:
        with self._sessions.begin() as session:
            row = self.add_version_in(session, user_id, idea_id, text, self._clock())
            return _idea_version(row) if row is not None else None

    @staticmethod
    def add_version_in(
        session: Session,
        user_id: str,
        idea_id: str,
        text: str,
        now: datetime,
        *,
        base_version: int | None = None,
    ) -> IdeaVersionRow | None:
        # Take a write lock before inspecting the latest immutable version.
        idea = session.scalar(
            update(IdeaRow)
            .where(
                IdeaRow.id == idea_id,
                IdeaRow.user_id == user_id,
            )
            .values(latest_version=IdeaRow.latest_version)
            .returning(IdeaRow)
        )
        if idea is None:
            return None
        if base_version is not None and idea.latest_version != base_version:
            raise IdeaVersionConflict
        latest = session.get(IdeaVersionRow, (idea_id, idea.latest_version))
        if latest is not None and latest.text == text:
            if base_version is not None:
                raise IdeaVersionConflict
            return latest
        idea.latest_version += 1
        row = IdeaVersionRow(
            idea_id=idea_id, version=idea.latest_version, text=text, created_at=now
        )
        session.add(row)
        session.flush()
        return row

    def list_for_user(self, user_id: str) -> list[IdeaListing]:
        with self._sessions() as session:
            ideas = session.execute(
                select(IdeaRow, IdeaVersionRow.created_at)
                .join(
                    IdeaVersionRow,
                    and_(
                        IdeaVersionRow.idea_id == IdeaRow.id,
                        IdeaVersionRow.version == IdeaRow.latest_version,
                    ),
                )
                .where(IdeaRow.user_id == user_id)
                .order_by(IdeaRow.created_at.desc(), IdeaRow.id)
            ).all()
            decisions: dict[str, tuple[Decision, datetime]] = {}
            if ideas:
                verdicts = session.execute(
                    select(VerdictRow.idea_id, VerdictRow.decision, VerdictRow.created_at)
                    .join(RunRow, RunRow.id == VerdictRow.run_id)
                    .where(RunRow.user_id == user_id)
                    .order_by(VerdictRow.created_at, VerdictRow.run_id)
                )
                decisions = {
                    idea_id: (Decision(value), stamp) for idea_id, value, stamp in verdicts
                }
            result: list[IdeaListing] = []
            for row, version_stamp in ideas:
                decision, verdict_stamp = decisions.get(row.id, (None, version_stamp))
                result.append(
                    IdeaListing(
                        _idea(row),
                        row.latest_version,
                        row.created_at,
                        decision,
                        max(version_stamp, verdict_stamp),
                    )
                )
            return result

    def versions(self, user_id: str, idea_id: str) -> tuple[Idea, list[VersionListing]] | None:
        with self._sessions() as session:
            idea = session.scalar(
                select(IdeaRow).where(IdeaRow.id == idea_id, IdeaRow.user_id == user_id)
            )
            if idea is None:
                return None
            rows = session.scalars(
                select(IdeaVersionRow)
                .where(IdeaVersionRow.idea_id == idea_id)
                .order_by(IdeaVersionRow.version)
            ).all()
            latest_verdicts: dict[int, VerdictRow] = {}
            for verdict_row in session.scalars(
                select(VerdictRow)
                .join(RunRow, RunRow.id == VerdictRow.run_id)
                .where(VerdictRow.idea_id == idea_id, RunRow.user_id == user_id)
                .order_by(VerdictRow.created_at, VerdictRow.run_id)
            ):
                latest_verdicts[verdict_row.idea_version] = verdict_row
            listings = []
            for row in rows:
                found = latest_verdicts.get(row.version)
                context = (
                    EvaluationContext.model_validate(found.evaluation)
                    if found is not None and found.evaluation is not None
                    else None
                )
                listings.append(
                    VersionListing(
                        _idea_version(row),
                        found.run_id if found else None,
                        Verdict.model_validate(found.payload) if found else None,
                        tuple(context.reviews) if context else (),
                    )
                )
            return _idea(idea), listings

    def version_text(self, idea_id: str, version: int) -> str | None:
        with self._sessions() as session:
            row = session.get(IdeaVersionRow, (idea_id, version))
            return row.text if row else None


class SqlRunRepository:
    def __init__(self, sessions: sessionmaker[Session], clock: Clock = utc_now) -> None:
        self._sessions = sessions
        self._clock = clock

    def create(
        self,
        run_id: str,
        user_id: str,
        idea_id: str | None,
        idea_version: int | None,
        profile: StudentProfile,
        evidence_mode: str,
        idempotency_key: str | None,
        fingerprint: str | None,
        notice: str,
        *,
        discover: DiscoverRequest | None = None,
        challenge: ClaimChallenge | None = None,
        validation: ValidateRequest | None = None,
    ) -> tuple[RunRecord, bool]:
        if idempotency_key is not None:
            existing = self.find_by_key(user_id, idempotency_key)
            if existing is not None:
                return existing, False
        now = self._clock()
        waiting = discover is not None and discover.max_ideas > 2
        workflow = (
            Workflow.CHALLENGE
            if challenge
            else (Workflow.DISCOVER if discover else Workflow.VALIDATE)
        )
        try:
            with self._sessions.begin() as session:
                if validation is not None:
                    assert idea_id is not None
                    if idempotency_key is not None:
                        # Serialize same-owner submissions before changing idea history.
                        session.execute(
                            update(UserRow)
                            .where(UserRow.id == user_id)
                            .values(created_at=UserRow.created_at)
                        )
                        existing_row = session.scalar(
                            select(RunRow).where(
                                RunRow.user_id == user_id,
                                RunRow.idempotency_key == idempotency_key,
                            )
                        )
                        if existing_row is not None:
                            return _run(existing_row), False
                    if validation.idea_id is None:
                        version = SqlIdeaRepository.create_in(
                            session,
                            user_id,
                            idea_id,
                            validation.title or validation.idea_text[:80],
                            validation.idea_text,
                            now,
                        )
                    else:
                        found = SqlIdeaRepository.add_version_in(
                            session,
                            user_id,
                            idea_id,
                            validation.idea_text,
                            now,
                            base_version=validation.base_version,
                        )
                        if found is None:
                            raise NotFound
                        version = found
                    idea_version = version.version
                session.add(
                    RunRow(
                        id=run_id,
                        user_id=user_id,
                        idea_id=idea_id,
                        idea_version=idea_version,
                        workflow=workflow,
                        challenge_request=challenge.model_dump(mode="json") if challenge else None,
                        status=RunState.WAITING_FOR_APPROVAL if waiting else RunState.QUEUED,
                        discover_request=discover.model_dump(mode="json") if discover else None,
                        profile_version=profile.version,
                        profile_snapshot=profile.model_dump(mode="json"),
                        evidence_mode=evidence_mode,
                        idempotency_key=idempotency_key,
                        request_fingerprint=fingerprint,
                        cost_usd=0.0,
                        event_seq=0,
                        trace_seq=0,
                        created_at=now,
                        updated_at=now,
                    )
                )
                session.flush()
                if waiting:
                    assert discover is not None
                    self._event(
                        session,
                        run_id,
                        ProgressKind.APPROVAL,
                        f"Approve validation of up to {discover.max_ideas} ideas (estimated $0).",
                    )
                else:
                    self._event(session, run_id, ProgressKind.STATUS, notice)
        except IntegrityError:
            existing = self.find_by_key(user_id, idempotency_key) if idempotency_key else None
            if existing is None:
                raise
            return existing, False
        record = self.get(run_id)
        if record is None:  # pragma: no cover
            raise RuntimeError("run vanished after creation")
        return record, True

    def find_by_key(self, user_id: str, key: str) -> RunRecord | None:
        with self._sessions() as session:
            row = session.scalar(
                select(RunRow).where(RunRow.user_id == user_id, RunRow.idempotency_key == key)
            )
            return _run(row) if row else None

    def get(self, run_id: str, user_id: str | None = None) -> RunRecord | None:
        with self._sessions() as session:
            query = select(RunRow).where(RunRow.id == run_id)
            if user_id is not None:
                query = query.where(RunRow.user_id == user_id)
            row = session.scalar(query)
            return _run(row) if row else None

    def stale(self, states: list[RunState], older_than: datetime) -> list[RunRecord]:
        """Runs last updated before ``older_than`` that are still in one of ``states``."""
        with self._sessions() as session:
            rows = session.scalars(
                select(RunRow)
                .where(
                    RunRow.status.in_([state.value for state in states]),
                    RunRow.updated_at < older_than,
                )
                .order_by(RunRow.updated_at)
                .limit(100)
            ).all()
            return [_run(row) for row in rows]

    def transition(self, run_id: str, target: RunState, message: str) -> bool:
        with self._sessions.begin() as session:
            row = self._lock_run(session, run_id)
            if row is None or row.status == RunState.WAITING_FOR_APPROVAL:
                return False
            if not self._cas(session, run_id, target):
                return False
            self._event(session, run_id, ProgressKind.STATUS, message)
            return True

    def request_clarification(self, run_id: str, question: str) -> bool:
        with self._sessions.begin() as session:
            row = self._lock_run(session, run_id)
            control = session.get(RunControlRow, run_id)
            if (
                row is None
                or row.workflow != Workflow.VALIDATE
                or row.clarification_question is not None
                or control is None
                or control.approval is not None
                or UnitsBudget.model_validate(control.reserved) != UnitsBudget()
                or not self._cas(session, run_id, RunState.WAITING_FOR_ANSWER)
            ):
                return False
            row.clarification_question = question
            self._event(
                session, run_id, ProgressKind.STATUS, "Clarification required before evaluation."
            )
            return True

    def answer_clarification(self, run_id: str, user_id: str, answer: str) -> bool:
        with self._sessions.begin() as session:
            row = self._lock_run(session, run_id, user_id)
            if row is None or row.workflow != Workflow.VALIDATE or not row.clarification_question:
                return False
            if row.clarification_answer is not None:
                return row.clarification_answer == answer
            control = session.get(RunControlRow, run_id)
            if (
                control is None
                or control.approval is not None
                or UnitsBudget.model_validate(control.reserved) != UnitsBudget()
                or not self._cas(
                    session, run_id, RunState.QUEUED, source=RunState.WAITING_FOR_ANSWER
                )
            ):
                return False
            row.clarification_answer = answer
            # Requeue with a new ledger only from this verified zero-reservation checkpoint.
            session.delete(control)
            self._event(
                session, run_id, ProgressKind.STATUS, "Clarification received. Evaluation queued."
            )
            return True

    def _lock_run(
        self,
        session: Session,
        run_id: str,
        user_id: str | None = None,
    ) -> RunRow | None:
        lock = update(RunRow).where(RunRow.id == run_id)
        if user_id is not None:
            lock = lock.where(RunRow.user_id == user_id)
        # Serialize state and ledger updates in the same order on SQLite and PostgreSQL.
        return session.scalar(lock.values(status=RunRow.status).returning(RunRow))

    def claim_run(self, run_id: str, body: StartRun) -> RunClaim:
        with self._sessions.begin() as session:
            row = self._lock_run(session, run_id)
            if row is None:
                return RunClaim(started=False)
            control = session.get(RunControlRow, run_id)
            if row.status == RunState.QUEUED and control is None:
                if not self._cas(session, run_id, RunState.RUNNING):
                    return RunClaim(started=False)
                session.add(
                    RunControlRow(
                        run_id=run_id,
                        limits=body.limits.model_dump(),
                        reserved=UnitsBudget().model_dump(),
                    )
                )
                message = {
                    Workflow.VALIDATE: "Validation started.",
                    Workflow.DISCOVER: "Discovery started.",
                    Workflow.CHALLENGE: "Claim challenge started.",
                }[Workflow(row.workflow)]
                self._event(session, run_id, ProgressKind.STATUS, message)
                return RunClaim(started=True)
            if (
                row.status != RunState.WAITING_FOR_APPROVAL
                or control is None
                or not control.approval
            ):
                return RunClaim(started=False)
            approval = ApprovalView.model_validate(control.approval)
            if self._expire_approval(session, control, approval):
                return RunClaim(started=False)
            if approval.status != "approved":
                return RunClaim(started=False)
            if (
                approval.plan.config_version != body.config_version
                or approval.plan.current != body.limits
            ):
                self._cas(session, run_id, RunState.FAILED, error="approval_configuration_changed")
                invalidated = approval.model_copy(update={"status": "invalidated"})
                self._save_approval(control, invalidated)
                self._approval_event(
                    session, control, invalidated, "approval_configuration_changed"
                )
                return RunClaim(started=False)
            if (
                control.root_step is None
                or UnitsBudget.model_validate(control.reserved) != UnitsBudget()
            ):
                return RunClaim(started=False)
            if not self._cas(session, run_id, RunState.RUNNING):
                return RunClaim(started=False)
            control.limits = body.limits.plus(approval.plan.increase).model_dump()
            consumed = approval.model_copy(
                update={"status": "consumed", "consumed_at": self._clock()}
            )
            self._save_approval(control, consumed)
            self._approval_event(session, control, consumed, "approval_consumed")
            return RunClaim(started=True, root_step=control.root_step, approval=consumed)

    def reserve_budget(self, run_id: str, units: UnitsBudget) -> bool:
        with self._sessions.begin() as session:
            row = self._lock_run(session, run_id)
            if row is None or row.status != RunState.RUNNING:
                return False
            control = session.get(RunControlRow, run_id)
            if control is None:
                return False
            try:
                proposed = UnitsBudget.model_validate(control.reserved).plus(units)
            except ValueError:
                return False
            if not proposed.fits(UnitsBudget.model_validate(control.limits)):
                return False
            control.reserved = proposed.model_dump()
            return True

    def request_approval(self, run_id: str, body: PauseApproval) -> bool:
        with self._sessions.begin() as session:
            row = self._lock_run(session, run_id)
            control = session.get(RunControlRow, run_id) if row is not None else None
            if (
                row is None
                or row.status != RunState.RUNNING
                or control is None
                or control.approval is not None
                or UnitsBudget.model_validate(control.reserved) != UnitsBudget()
                or UnitsBudget.model_validate(control.limits) != body.plan.current
            ):
                return False
            root = session.get(TraceRow, (run_id, body.root_step))
            if root is None or root.payload.get("operation") != "validate_started":
                return False
            now = self._clock()
            approval = ApprovalView(
                id=f"approval_{run_id}",
                run_id=run_id,
                status="pending",
                plan=body.plan,
                created_at=now,
                expires_at=now + timedelta(seconds=body.ttl_seconds),
            )
            if not self._cas(session, run_id, RunState.WAITING_FOR_APPROVAL):
                return False
            control.root_step = body.root_step
            self._save_approval(control, approval)
            self._approval_event(session, control, approval, "approval_required")
            return True

    def approval_for(self, run_id: str, user_id: str) -> ApprovalView | None:
        with self._sessions.begin() as session:
            if self._lock_run(session, run_id, user_id) is None:
                raise NotFound
            control = session.get(RunControlRow, run_id)
            if control is None or control.approval is None:
                return None
            approval = ApprovalView.model_validate(control.approval)
            return self._expire_approval(session, control, approval) or approval

    def decide_approval(
        self,
        run_id: str,
        user_id: str,
        approval_id: str,
        body: ApprovalDecision,
    ) -> ApprovalView:
        with self._sessions.begin() as session:
            row = self._lock_run(session, run_id, user_id)
            control = session.get(RunControlRow, run_id) if row is not None else None
            if row is None or control is None or control.approval is None:
                raise NotFound
            approval = ApprovalView.model_validate(control.approval)
            if approval.id != approval_id:
                raise NotFound
            expired = self._expire_approval(session, control, approval)
            if expired:
                return expired
            if approval.status == "expired":
                return approval
            wanted = "approved" if body.decision == "approve" else "declined"
            if approval.status == wanted or (
                wanted == "approved" and approval.status == "consumed"
            ):
                return approval
            if approval.status != "pending" or row.status != RunState.WAITING_FOR_APPROVAL:
                raise ApprovalConflict
            decided = approval.model_copy(update={"status": wanted, "decided_at": self._clock()})
            self._save_approval(control, decided)
            if wanted == "declined":
                self._cas(session, run_id, RunState.FAILED, error="approval_declined")
            self._approval_event(session, control, decided, f"approval_{wanted}")
            return decided

    def recover_approvals(self) -> list[str]:
        now = self._clock()
        with self._sessions() as session:
            candidates = session.scalars(
                select(RunControlRow.run_id)
                .join(RunRow, RunRow.id == RunControlRow.run_id)
                .where(
                    RunRow.status == RunState.WAITING_FOR_APPROVAL,
                    or_(
                        RunControlRow.approval_status == "approved",
                        and_(
                            RunControlRow.approval_status == "pending",
                            RunControlRow.approval_expiry <= now,
                        ),
                    ),
                )
                .order_by(RunControlRow.approval_expiry)
                .limit(100)
            ).all()
        ready = []
        for run_id in candidates:
            with self._sessions.begin() as session:
                row = self._lock_run(session, run_id)
                control = session.get(RunControlRow, run_id) if row is not None else None
                if (
                    row is None
                    or row.status != RunState.WAITING_FOR_APPROVAL
                    or control is None
                    or not control.approval
                ):
                    continue
                approval = ApprovalView.model_validate(control.approval)
                if (
                    not self._expire_approval(session, control, approval)
                    and approval.status == "approved"
                ):
                    ready.append(run_id)
        return ready

    @staticmethod
    def _save_approval(control: RunControlRow, approval: ApprovalView) -> None:
        control.approval = approval.model_dump(mode="json")
        control.approval_status = approval.status
        control.approval_expiry = approval.expires_at

    def _expire_approval(
        self,
        session: Session,
        control: RunControlRow,
        approval: ApprovalView,
    ) -> ApprovalView | None:
        now = self._clock()
        if approval.status not in ("pending", "approved") or approval.expires_at > now:
            return None
        if not self._cas(
            session,
            approval.run_id,
            RunState.FAILED,
            error="approval_expired",
            source=RunState.WAITING_FOR_APPROVAL,
        ):
            return None
        expired = approval.model_copy(
            update={"status": "expired", "decided_at": approval.decided_at or now}
        )
        self._save_approval(control, expired)
        self._approval_event(session, control, expired, "approval_expired")
        return expired

    def _approval_event(
        self,
        session: Session,
        control: RunControlRow,
        approval: ApprovalView,
        operation: str,
    ) -> None:
        self._event(
            session, approval.run_id, ProgressKind.APPROVAL, operation, action_id=approval.id
        )
        now = self._clock()
        failed = operation in {
            "approval_declined",
            "approval_expired",
            "approval_configuration_changed",
        }
        self._append_trace(
            session,
            TraceRecord(
                run_id=approval.run_id,
                trace_id=approval.run_id,
                step_id=1,
                parent_step=control.root_step,
                agent="orchestrator",
                kind=TraceKind.DECISION,
                module=TraceModule.ORCHESTRATOR,
                operation=operation,
                outcome=TraceOutcome.FAILED if failed else TraceOutcome.SUCCEEDED,
                error=operation if failed else None,
                error_category=operation if failed else None,
                started_at=now,
                finished_at=now,
                ts=now,
                latency_ms=0,
            ),
        )

    def finish_succeeded(
        self,
        run_id: str,
        verdict: Verdict,
        message: str,
        replay: ReplayInputs | None = None,
        *,
        evaluation: EvaluationContext | None = None,
    ) -> bool:
        """Persist the verdict and the terminal state atomically; a second call is a no-op."""
        with self._sessions.begin() as session:
            if not self._cas(session, run_id, RunState.SUCCEEDED):
                return False
            session.add(
                VerdictRow(
                    run_id=run_id,
                    idea_id=verdict.idea_id,
                    idea_version=verdict.version,
                    decision=verdict.verdict.value,
                    payload=verdict.model_dump(mode="json"),
                    evaluation=evaluation.model_dump(mode="json") if evaluation else None,
                    created_at=self._clock(),
                )
            )
            if replay is not None:
                record_replay(session, verdict, replay, self._clock())
            self._event(session, run_id, ProgressKind.RESULT, message)
            return True

    def finish_failed(self, run_id: str, error: str, message: str) -> bool:
        with self._sessions.begin() as session:
            # Active-worker failure and stale recovery cannot terminate a paused approval.
            row = self._lock_run(session, run_id)
            if row is None:
                return False
            source = RunState.RUNNING
            if row.workflow != Workflow.VALIDATE and row.status == RunState.QUEUED:
                source = RunState.QUEUED
            if not self._cas(session, run_id, RunState.FAILED, error=error, source=source):
                return False
            self._event(session, run_id, ProgressKind.STATUS, message)
            return True

    def add_cost(self, run_id: str, cost_usd: float) -> None:
        with self._sessions.begin() as session:
            session.execute(
                update(RunRow)
                .where(RunRow.id == run_id)
                .values(cost_usd=RunRow.cost_usd + cost_usd)
            )

    def append_event(
        self,
        run_id: str,
        kind: ProgressKind,
        message: str,
        *,
        agent: str | None = None,
        tool: str | None = None,
        cost_usd: float | None = None,
    ) -> ProgressEvent | None:
        with self._sessions.begin() as session:
            return self._event(
                session, run_id, kind, message, agent=agent, tool=tool, cost_usd=cost_usd
            )

    def events_after(self, run_id: str, after: int, limit: int = 200) -> list[ProgressEvent]:
        with self._sessions() as session:
            rows = session.scalars(
                select(RunEventRow)
                .where(RunEventRow.run_id == run_id, RunEventRow.sequence > after)
                .order_by(RunEventRow.sequence)
                .limit(limit)
            ).all()
            return [ProgressEvent.model_validate(row.payload) for row in rows]

    def append_trace(self, record: TraceRecord) -> TraceRecord | None:
        with self._sessions.begin() as session:
            return self._append_trace(session, record)

    def _append_trace(self, session: Session, record: TraceRecord) -> TraceRecord | None:
        step = session.scalar(
            update(RunRow)
            .where(RunRow.id == record.run_id)
            # A trace's cost (for example hosted inference) is added to the run's total.
            .values(trace_seq=RunRow.trace_seq + 1, cost_usd=RunRow.cost_usd + record.cost_usd)
            .returning(RunRow.trace_seq)
        )
        if step is None:
            return None
        if record.trace_id is not None and record.parent_step is not None:
            parent = session.get(TraceRow, (record.run_id, record.parent_step))
            if parent is None or parent.payload.get("trace_id") != record.trace_id:
                raise InvalidTraceParent
        stored = record.model_copy(update={"step_id": step})
        session.add(
            TraceRow(run_id=record.run_id, step_id=step, payload=stored.model_dump(mode="json"))
        )
        return stored

    def list_for_user(self, user_id: str, limit: int, offset: int) -> list[RunRecord]:
        with self._sessions() as session:
            rows = session.scalars(
                select(RunRow)
                .where(RunRow.user_id == user_id)
                .order_by(RunRow.created_at.desc(), RunRow.id.desc())
                .offset(offset)
                .limit(limit)
            )
            return [_run(row) for row in rows]

    def traces(self, run_id: str, *, after: int = 0, limit: int | None = None) -> list[TraceRecord]:
        query = (
            select(TraceRow)
            .where(TraceRow.run_id == run_id, TraceRow.step_id > after)
            .order_by(TraceRow.step_id)
            .limit(limit)
        )
        with self._sessions() as session:
            return [TraceRecord.model_validate(row.payload) for row in session.scalars(query)]

    def traces_for_runs(self, run_ids: list[str]) -> list[TraceRecord]:
        with self._sessions() as session:
            query = select(TraceRow).where(TraceRow.run_id.in_(run_ids))
            return [TraceRecord.model_validate(row.payload) for row in session.scalars(query)]

    def replay_expiry(self, user_id: str, run_id: str) -> datetime | None:
        with self._sessions() as session:
            return session.scalar(
                select(ReplayRow.expires_at)
                .join(RunRow, RunRow.id == ReplayRow.run_id)
                .where(RunRow.user_id == user_id, ReplayRow.run_id == run_id)
            )

    def export_replay(self, user_id: str, run_id: str) -> str | None:
        with self._sessions() as session:
            return session.scalar(
                select(ReplayRow.payload)
                .join(RunRow, RunRow.id == ReplayRow.run_id)
                .where(
                    RunRow.user_id == user_id,
                    ReplayRow.run_id == run_id,
                    ReplayRow.expires_at > self._clock(),
                )
            )

    def verdict(self, run_id: str) -> Verdict | None:
        with self._sessions() as session:
            row = session.scalar(
                select(VerdictRow)
                .join(RunRow, RunRow.id == VerdictRow.run_id)
                .where(VerdictRow.run_id == run_id, RunRow.workflow == Workflow.VALIDATE)
            )
            return Verdict.model_validate(row.payload) if row else None

    def discovery(self, run_id: str) -> DiscoveryResult | None:
        with self._sessions() as session:
            row = session.get(RunRow, run_id)
            if row is None or row.discover_result is None:
                return None
            return DiscoveryResult.model_validate(row.discover_result)

    def decide_discovery(self, run_id: str, user_id: str, approve: bool) -> bool:
        target = RunState.QUEUED if approve else RunState.CANCELLED
        with self._sessions.begin() as session:
            changed = session.scalar(
                update(RunRow)
                .where(
                    RunRow.id == run_id,
                    RunRow.user_id == user_id,
                    RunRow.workflow == Workflow.DISCOVER,
                    RunRow.status == RunState.WAITING_FOR_APPROVAL,
                )
                .values(status=target, updated_at=self._clock())
                .returning(RunRow.id)
            )
            if changed is None:
                return False
            message = "Discovery approved and queued." if approve else "Discovery declined."
            self._event(session, run_id, ProgressKind.APPROVAL, message)
            now = self._clock()
            self._append_trace(
                session,
                TraceRecord(
                    run_id=run_id,
                    trace_id=run_id,
                    step_id=1,
                    agent="orchestrator",
                    kind=TraceKind.DECISION,
                    module=TraceModule.ORCHESTRATOR,
                    operation="discovery_approved" if approve else "discovery_declined",
                    outcome=TraceOutcome.SUCCEEDED,
                    started_at=now,
                    finished_at=now,
                    ts=now,
                    latency_ms=0,
                ),
            )
            return True

    def finish_discovery(self, run_id: str, result: FinishDiscovery) -> bool:
        with self._sessions.begin() as session:
            row = session.get(RunRow, run_id)
            if row is None or row.workflow != Workflow.DISCOVER:
                return False
            if not self._cas(session, run_id, RunState.SUCCEEDED):
                return False
            drafts = (
                {outcome.idea.idea_id: outcome.idea for outcome in result.debate.survivors}
                if result.debate
                else {}
            )
            now = self._clock()
            for idea in result.ranked_ideas:
                evaluation = result.evaluations.get(idea.idea_id)
                assert idea.debate_idea_id is not None
                draft = drafts[idea.debate_idea_id]
                session.add(
                    IdeaRow(
                        id=idea.idea_id,
                        user_id=row.user_id,
                        title=draft.title,
                        source=IdeaOrigin.GENERATED,
                        latest_version=1,
                        created_at=now,
                    )
                )
                session.flush()
                session.add(
                    IdeaVersionRow(
                        idea_id=idea.idea_id,
                        version=1,
                        text=draft.pitch,
                        created_at=now,
                    )
                )
                session.add(
                    VerdictRow(
                        run_id=run_id,
                        idea_id=idea.idea_id,
                        idea_version=1,
                        decision=idea.verdict.verdict,
                        payload=idea.verdict.model_dump(mode="json"),
                        evaluation=evaluation.model_dump(mode="json") if evaluation else None,
                        created_at=now,
                    )
                )
            row.discover_result = result.model_dump(mode="json", exclude={"evaluations"})
            self._event(
                session, run_id, ProgressKind.RESULT, f"Discovery finished: {result.outcome}."
            )
            return True

    def evaluation(self, run_id: str, idea_id: str) -> EvaluationContext | None:
        with self._sessions() as session:
            result = session.get(VerdictRow, (run_id, idea_id))
            if result is None or result.evaluation is None:
                return None
            return EvaluationContext.model_validate(result.evaluation)

    def idea_verdict(self, run_id: str, idea_id: str) -> Verdict | None:
        with self._sessions() as session:
            row = session.get(VerdictRow, (run_id, idea_id))
            return Verdict.model_validate(row.payload) if row is not None else None

    def budget(self, user_id: str, run_id: str) -> BudgetRead | None:
        with self._sessions() as session:
            run = session.get(RunRow, run_id)
            if run is None or run.user_id != user_id:
                raise NotFound
            control = session.get(RunControlRow, run_id)
            return (
                BudgetRead(
                    limits=UnitsBudget.model_validate(control.limits),
                    reserved=UnitsBudget.model_validate(control.reserved),
                )
                if control
                else None
            )

    def challenge_base(
        self, user_id: str, idea_id: str, request: ClaimChallenge
    ) -> EvaluationContext:
        with self._sessions() as session:
            idea = session.get(IdeaRow, idea_id)
            if idea is None or idea.user_id != user_id:
                raise NotFound
            if idea.latest_version != request.version:
                raise ChallengeConflict
            base = session.get(VerdictRow, (request.base_run_id, idea_id))
            if base is None or base.idea_version != request.version:
                raise NotFound
            source_run = session.get(RunRow, request.base_run_id)
            if (
                source_run is None
                or source_run.user_id != user_id
                or source_run.evidence_mode != "live"
            ):
                raise ChallengeUnavailable
            if base.evaluation is None:
                raise ChallengeUnavailable
            context = EvaluationContext.model_validate(base.evaluation)
            if not any(score.dimension == request.dimension for score in context.baseline.scores):
                raise ChallengeUnavailable
            # Pin the verdict that is currently displayed for this version.
            latest = session.scalar(
                select(VerdictRow.run_id)
                .where(VerdictRow.idea_id == idea_id, VerdictRow.idea_version == request.version)
                .order_by(VerdictRow.created_at.desc(), VerdictRow.run_id.desc())
                .limit(1)
            )
            if latest != request.base_run_id:
                raise ChallengeConflict
            return context

    def challenge_result(self, run_id: str) -> ChallengeResult | None:
        with self._sessions() as session:
            row = session.get(RunRow, run_id)
            if row is None or row.challenge_result is None:
                return None
            return ChallengeResult.model_validate(row.challenge_result)

    def finish_challenge(self, run_id: str, body: FinishChallenge) -> bool:
        result = body.result
        with self._sessions.begin() as session:
            row = session.get(RunRow, run_id)
            if row is None or row.workflow != Workflow.CHALLENGE or row.status != RunState.RUNNING:
                return False
            if not self._cas(session, run_id, RunState.SUCCEEDED):
                return False
            if result.verdict is not None:
                self._publish_challenge(session, row, body)
            row.challenge_result = result.model_dump(mode="json")
            self._event(session, run_id, ProgressKind.RESULT, f"Challenge {result.disposition}.")
            return True

    def _publish_challenge(self, session: Session, row: RunRow, body: FinishChallenge) -> None:
        verdict, evaluation = body.result.verdict, body.evaluation
        assert verdict is not None and evaluation is not None and row.idea_version is not None
        version = session.scalar(
            update(IdeaRow)
            .where(
                IdeaRow.id == row.idea_id,
                IdeaRow.user_id == row.user_id,
                IdeaRow.latest_version == row.idea_version,
            )
            .values(latest_version=IdeaRow.latest_version + 1)
            .returning(IdeaRow.latest_version)
        )
        if version is None:
            raise ChallengeConflict
        latest = session.scalar(
            select(VerdictRow.run_id)
            .where(VerdictRow.idea_id == row.idea_id, VerdictRow.idea_version == row.idea_version)
            .order_by(VerdictRow.created_at.desc(), VerdictRow.run_id.desc())
            .limit(1)
        )
        if latest != body.result.request.base_run_id:
            raise ChallengeConflict
        previous = session.get(IdeaVersionRow, (row.idea_id, row.idea_version))
        if previous is None:
            raise ChallengeConflict
        now = self._clock()
        session.add(
            IdeaVersionRow(
                idea_id=verdict.idea_id,
                version=version,
                text=previous.text,
                created_at=now,
            )
        )
        session.flush()
        row.idea_version = version
        session.add(
            VerdictRow(
                run_id=row.id,
                idea_id=verdict.idea_id,
                idea_version=version,
                decision=verdict.verdict,
                payload=verdict.model_dump(mode="json"),
                evaluation=evaluation.model_dump(mode="json"),
                created_at=now,
            )
        )

    def _cas(
        self,
        session: Session,
        run_id: str,
        target: RunState,
        *,
        error: str | None = None,
        source: RunState | None = None,
    ) -> bool:
        """Move a run only along a legal edge; stale or contradictory requests change nothing."""
        values: dict[str, object] = {"status": target.value, "updated_at": self._clock()}
        if error is not None:
            values["error"] = error
        allowed = [
            state.value for state in sources_for(target) if source is None or state == source
        ]
        statement = update(RunRow).where(RunRow.id == run_id, RunRow.status.in_(allowed))
        if target == RunState.RUNNING:
            statement = statement.where(
                (RunRow.workflow != Workflow.DISCOVER) | (RunRow.status == RunState.QUEUED)
            )
        result = session.execute(statement.values(**values))
        return bool(result.rowcount)  # type: ignore[attr-defined]

    def _event(
        self,
        session: Session,
        run_id: str,
        kind: ProgressKind,
        message: str,
        *,
        agent: str | None = None,
        tool: str | None = None,
        cost_usd: float | None = None,
        action_id: str | None = None,
    ) -> ProgressEvent | None:
        counter = session.execute(
            update(RunRow)
            .where(RunRow.id == run_id)
            .values(event_seq=RunRow.event_seq + 1)
            .returning(RunRow.event_seq, RunRow.status)
        ).first()
        if counter is None:
            return None
        sequence, status = counter
        event = ProgressEvent(
            run_id=run_id,
            sequence=sequence,
            kind=kind,
            status=RunState(status),
            ts=self._clock(),
            agent=agent,
            action_id=action_id,
            tool=tool,
            cost_usd=cost_usd,
            message=message[:500],
        )
        session.add(
            RunEventRow(run_id=run_id, sequence=sequence, payload=event.model_dump(mode="json"))
        )
        return event


def _user(row: UserRow) -> UserRecord:
    return UserRecord(row.id, row.email, row.password_hash, row.created_at)


def _profile_input(row: ProfileRow) -> ProfileInput:
    return ProfileInput(
        skills=list(row.skills),
        hours_per_week=row.hours_per_week,
        weeks_available=row.weeks_available,
        team_size=row.team_size,
        compute=Compute(row.compute),
        goal=Goal(row.goal),
        interests=list(row.interests),
    )


def _profile(row: ProfileRow) -> StudentProfile:
    return StudentProfile(
        user_id=row.user_id,
        version=row.version,
        **_profile_input(row).model_dump(),
    )


def _idea(row: IdeaRow) -> Idea:
    return Idea(id=row.id, user_id=row.user_id, title=row.title, source=IdeaOrigin(row.source))


def _idea_version(row: IdeaVersionRow) -> IdeaVersion:
    return IdeaVersion(
        idea_id=row.idea_id, version=row.version, text=row.text, created_at=row.created_at
    )


def _run(row: RunRow) -> RunRecord:
    return RunRecord(
        id=row.id,
        user_id=row.user_id,
        idea_id=row.idea_id,
        idea_version=row.idea_version,
        workflow=Workflow(row.workflow),
        status=RunState(row.status),
        profile_version=row.profile_version,
        profile=StudentProfile.model_validate(row.profile_snapshot),
        evidence_mode="mock" if row.evidence_mode == "mock" else "live",
        discover_request=(
            DiscoverRequest.model_validate(row.discover_request) if row.discover_request else None
        ),
        challenge_request=(
            ClaimChallenge.model_validate(row.challenge_request) if row.challenge_request else None
        ),
        cost_usd=row.cost_usd,
        error=row.error,
        request_fingerprint=row.request_fingerprint,
        clarification_question=row.clarification_question,
        clarification_answer=row.clarification_answer,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )
