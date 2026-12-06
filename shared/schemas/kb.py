"""Contracts for the tool layer (M5), scouts (M4) and knowledge base (M6/M6i). Version 1."""

from datetime import date, datetime
from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, Field, HttpUrl, StringConstraints, model_validator

from shared.schemas.common import (
    CitationId,
    Contract,
    Count,
    Identifier,
    ShortText,
    Text,
    V1Contract,
    VersionTag,
)
from shared.schemas.runs import DownstreamAttempt

Source = Literal["hackernews", "github", "devto"]
SOURCES: tuple[Source, ...] = ("hackernews", "github", "devto")

# Parameter values are short scalar strings or integers. Anything else is rejected at M5.
ParamValue = (
    Annotated[str, StringConstraints(max_length=256, pattern=r"^[^\x00-\x1f\x7f]*$")]
    | Annotated[int, Field(strict=True, ge=0, le=10**12)]
)


# ---------------------------------------------------------------- M5 tool layer


class FetchRequest(V1Contract):
    """Ask M5 to call one named endpoint of one allow-listed source. No URLs are accepted."""

    source: Source
    endpoint: Identifier
    params: dict[Identifier, ParamValue] = {}
    max_attempts: Annotated[int, Field(strict=True, ge=1, le=5)] | None = None


class FetchResponse(V1Contract):
    source: Source
    endpoint: Identifier
    status: int
    fetched_at: AwareDatetime
    cached: bool
    sanitized_fields: Count  # string fields where instruction-like text was neutralised
    data: object
    attempts: list[DownstreamAttempt] = []


# ---------------------------------------------------------------- M4 scouts


class ScoutRecord(V1Contract):
    """One normalized public record from a scout. Untrusted text, already sanitized by M5."""

    source: Source
    source_record_id: Identifier
    url: HttpUrl  # public page of the record on its platform
    project_url: HttpUrl | None = None  # the project the record points to, when known
    title: Text
    summary: Annotated[str, StringConstraints(max_length=4096)] = ""
    tags: list[Identifier] = []
    published_at: AwareDatetime | None = None
    fetched_at: AwareDatetime
    score: int | None = None  # platform popularity signal (points, stars, reactions)
    license: ShortText | None = None


class ScoutRunRequest(V1Contract):
    source: Source
    max_records: Annotated[int, Field(strict=True, gt=0, le=2000)] = 100
    query: Annotated[str, StringConstraints(max_length=200)] | None = None  # on-demand search
    incremental: bool = True
    page_limit: Count | None = None


class ScoutRunReport(V1Contract):
    source: Source
    trigger: Literal["scheduled", "on_demand"]
    started_at: AwareDatetime
    finished_at: AwareDatetime
    requests: Count
    fetched: Count
    normalized: Count
    rejected: Count
    errors: list[ShortText]
    ingestion: "IngestionReport | None" = None
    page_attempts: list[DownstreamAttempt] = []


# ---------------------------------------------------------------- M6i ingestion


class IngestRequest(V1Contract):
    records: Annotated[list[ScoutRecord], Field(max_length=2000)]
    trigger: Literal["scheduled", "on_demand", "snapshot"] = "scheduled"


class IngestionReport(V1Contract):
    evaluation: Literal["queued", "coalesced", "disabled", "unavailable"] | None = None
    run_id: Identifier
    received: Count
    rejected: Count
    duplicates: Count  # records that matched an existing card or another record in the batch
    cards_added: Count
    cards_updated: Count
    sources_added: Count  # new platform mentions attached to an existing card
    chunks_written: Count
    embedding_model: VersionTag


# ---------------------------------------------------------------- M6 retrieval

RetrievalMode = Literal["keyword", "semantic", "hybrid", "hybrid_rerank"]


class SearchFilters(Contract):
    sources: list[Source] = []
    published_after: date | None = None
    published_before: date | None = None
    niches: list[Identifier] = []

    @model_validator(mode="after")
    def check_range(self) -> Self:
        if (
            self.published_after
            and self.published_before
            and self.published_after > self.published_before
        ):
            raise ValueError("published_after must not be later than published_before")
        return self


class SearchRequest(V1Contract):
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
    filters: SearchFilters = SearchFilters()
    limit: Annotated[int, Field(strict=True, gt=0, le=50)] = 10
    mode: RetrievalMode = "hybrid_rerank"


class SearchHit(Contract):
    evidence_id: CitationId  # "<card_id>#c<n>", the citation used everywhere downstream
    card_id: Identifier
    title: Text
    quote: Text
    source: Source
    url: HttpUrl
    project_url: HttpUrl | None = None
    other_sources: list[Source] = []  # same project seen on other platforms (one card)
    niche_tags: list[Identifier]
    published_at: date | None
    fetched_at: date
    score: float
    signals: dict[Identifier, float]  # per-stage scores, for explanation and debugging


class Coverage(Contract):
    niches: Count | None = None
    cards: Count
    chunks: Count
    cards_by_source: dict[str, int]
    newest_published: date | None
    oldest_published: date | None
    last_fetched: datetime | None
    stale_cards: Count  # fetched more than ``stale_after_days`` ago
    stale_after_days: int
    embedding_model: VersionTag | None


class AnalysisCard(Contract):
    card_id: Identifier
    evidence_id: CitationId
    name: str
    summary: str
    tags: list[str]
    taxonomy: list[str]
    platforms: list[Source]
    mentions: list[date]


MAX_ANALYSIS_CARDS = 5000
MAX_CARD_MENTIONS = 256


class AnalysisCatalog(V1Contract):
    cards: Annotated[list[AnalysisCard], Field(max_length=MAX_ANALYSIS_CARDS)]


class SearchResponse(V1Contract):
    query: Text
    mode: RetrievalMode
    filters: SearchFilters
    retrieved_at: AwareDatetime
    embedding_model: VersionTag
    items: list[SearchHit]
    sources_in_results: Count  # distinct platforms, for coverage checks downstream
    empty_reason: ShortText | None = None


ScoutRunReport.model_rebuild()
