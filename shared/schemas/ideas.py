"""Student, idea, and public evidence contracts."""

from datetime import date
from enum import StrEnum
from typing import Annotated, Self

from pydantic import AwareDatetime, Field, HttpUrl, model_validator

from shared.schemas.common import (
    CitationId,
    Identifier,
    NonNegative,
    PositiveInt,
    Text,
    V1Contract,
)


class Goal(StrEnum):
    STARTUP = "startup"
    PORTFOLIO = "portfolio"
    COURSE_PROJECT = "course_project"


class Compute(StrEnum):
    LAPTOP = "laptop"
    FREE_GPU = "free_gpu"
    PAID = "paid"


class IdeaOrigin(StrEnum):
    OWN = "own"
    GENERATED = "generated"


class CardStage(StrEnum):
    PROTOTYPE = "prototype"
    LAUNCHED = "launched"
    SEED = "seed"
    GROWTH = "growth"
    UNKNOWN = "unknown"


class StudentProfile(V1Contract):
    user_id: Identifier
    skills: list[Text]
    hours_per_week: Annotated[NonNegative, Field(le=168)]
    weeks_available: PositiveInt
    team_size: PositiveInt
    compute: Compute
    goal: Goal
    interests: list[Text]
    version: PositiveInt = 1


class Idea(V1Contract):
    id: Identifier
    user_id: Identifier
    title: Text
    source: IdeaOrigin


class IdeaVersion(V1Contract):
    idea_id: Identifier
    version: PositiveInt
    text: Text
    created_at: AwareDatetime


class IdeaCard(V1Contract):
    id: Identifier
    name: Text
    summary: Text
    problem: Text
    customer: Text
    niche_tags: list[Identifier]
    stage: CardStage
    funding_usd: NonNegative | None = None
    source: Identifier
    url: HttpUrl
    published_at: date | None = None
    fetched_at: date
    text: Text

    @model_validator(mode="after")
    def check_dates(self) -> Self:
        if self.published_at and self.published_at > self.fetched_at:
            raise ValueError("publication must be on or before the fetch date")
        return self


class EvidenceItem(V1Contract):
    evidence_id: CitationId
    card_id: Identifier
    quote: Text
    source_title: Text | None = None
    source: Identifier
    url: HttpUrl
    retrieved_at: AwareDatetime
    independent_source_id: Identifier

    @model_validator(mode="after")
    def check_citation(self) -> Self:
        if self.evidence_id.split("#")[0] != self.card_id:
            raise ValueError("citation must reference its parent card")
        return self
