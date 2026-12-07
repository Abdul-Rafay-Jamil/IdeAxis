"""Public M1 request and response contracts (API version 1)."""

from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, StringConstraints

from shared.schemas.challenge import ChallengeResult
from shared.schemas.common import (
    Contract,
    Identifier,
    NonNegative,
    PositiveInt,
    ShortText,
    Text,
    V1Contract,
)
from shared.schemas.critic import ReviewResponse
from shared.schemas.discovery import DiscoveryResult
from shared.schemas.ideas import Compute, EvidenceItem, Goal, Idea, IdeaVersion
from shared.schemas.runs import RunState, RunStatus
from shared.schemas.verdict import Decision, Verdict

Email = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        to_lower=True,
        max_length=254,
        pattern=r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9-]+(\.[a-zA-Z0-9-]+)+$",
    ),
]
# Length bounds follow current OWASP guidance; the password is never echoed or logged.
Password = Annotated[str, StringConstraints(min_length=12, max_length=128)]


class Credentials(Contract):
    email: Email
    password: Password


class LoginRequest(Contract):
    email: Email
    password: Annotated[str, StringConstraints(min_length=1, max_length=128)]


class RegisterResponse(V1Contract):
    user_id: Identifier
    email: Email


class TokenResponse(V1Contract):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: PositiveInt


class BrowserSession(V1Contract):
    email: Email
    expires_in: PositiveInt


class OnboardingDraft(Contract):
    skills: Annotated[list[ShortText], Field(max_length=50)]
    interests: Annotated[list[ShortText], Field(max_length=50)]


class OnboardingState(V1Contract):
    profile_complete: bool
    draft: OnboardingDraft | None


class ProfileInput(Contract):
    """Student-editable profile fields; identity and version are assigned by M2."""

    skills: Annotated[list[ShortText], Field(max_length=50)]
    hours_per_week: Annotated[NonNegative, Field(le=168)]
    weeks_available: Annotated[int, Field(strict=True, gt=0, le=104)]
    team_size: Annotated[int, Field(strict=True, gt=0, le=20)]
    compute: Compute
    goal: Goal
    interests: Annotated[list[ShortText], Field(max_length=50)]


class ValidateRequest(Contract):
    """Submit an idea. Omit ``idea_id`` for a new idea or supply it to add a version."""

    idea_text: Text
    title: ShortText | None = None
    idea_id: Identifier | None = None
    base_version: PositiveInt | None = None


class ValidateAccepted(V1Contract):
    run_id: Identifier
    idea_id: Identifier
    idea_version: PositiveInt
    status: RunState
    evidence_mode: Literal["mock", "live"]


class RunView(RunStatus):
    """Run status plus the idea version, profile version and evidence mode it used."""

    idea_id: Identifier | None
    idea_version: PositiveInt | None
    discovery: DiscoveryResult | None = None
    challenge: ChallengeResult | None = None
    reviews: list[ReviewResponse] = []
    profile_version: PositiveInt
    evidence_mode: Literal["mock", "live"]
    notice: Text | None = None
    clarification_question: ShortText | None = None


class IdeaSummary(Contract):
    idea: Idea
    latest_version: PositiveInt
    created_at: AwareDatetime
    updated_at: AwareDatetime | None = None
    latest_decision: Decision | None = None


class IdeaList(V1Contract):
    items: list[IdeaSummary]


class IdeaVersionView(Contract):
    version: IdeaVersion
    reviews: list[ReviewResponse] = []
    run_id: Identifier | None = None
    verdict: Verdict | None = None


class IdeaVersionList(V1Contract):
    idea: Idea
    versions: list[IdeaVersionView]


class EvaluationDetail(V1Contract):
    idea: Idea
    version: IdeaVersion
    verdict: Verdict
    evidence: list[EvidenceItem] = []
    withdrawn_evidence: list[EvidenceItem] = []
    reviews: list[ReviewResponse] = []
    challenge_available: bool = False
