"""M7 niche and trend contracts (version 1). Every finding cites knowledge-base evidence ids."""

from datetime import date
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, StringConstraints

from shared.schemas.common import (
    CitationId,
    Contract,
    Count,
    Identifier,
    ShortText,
    V1Contract,
    VersionTag,
)
from shared.schemas.kb import Source

TrendLabel = Literal["rising", "flat", "saturated", "insufficient_data"]
GapKind = Literal["complaint", "discontinued_incumbent", "sparse_subtopic"]
Month = Annotated[str, StringConstraints(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")]


class MonthPoint(Contract):
    month: Month
    mentions: Count  # source records dated in the month, across platforms
    launches: Count  # cards whose earliest dated record falls in the month


class Gap(Contract):
    """An opportunity grounded in cards. ``evidence_ids`` are real M6 citation ids."""

    gap_id: Identifier
    niche_id: Identifier
    kind: GapKind
    statement: ShortText
    evidence_ids: Annotated[list[CitationId], Field(min_length=1, max_length=10)]
    support: Annotated[int, Field(strict=True, ge=1)]  # how many cards show it
    method: ShortText


class Niche(Contract):
    niche_id: Identifier
    name: ShortText
    keywords: list[ShortText]
    card_count: Count
    platforms: dict[Source, int]
    series: list[MonthPoint]
    trend: TrendLabel
    # Relative change in the niche's share of all dated records, last 3 months against the 3
    # before; None when there is too little history overall.
    growth: float | None
    rank: Annotated[int, Field(strict=True, ge=1)]  # 1 = most promising; ordering, not a verdict
    representative_evidence: Annotated[list[CitationId], Field(max_length=5)]
    gap_ids: list[Identifier]


class AnalysisRequest(V1Contract):
    niche: Identifier | None = None  # a niche_id; None analyses every niche
    max_niches: Annotated[int, Field(strict=True, ge=1, le=50)] = 20
    max_gaps_per_niche: Annotated[int, Field(strict=True, ge=1, le=10)] = 5


class AnalysisResponse(V1Contract):
    generated_at: AwareDatetime
    snapshot_id: ShortText  # which knowledge-base snapshot the numbers come from
    method: VersionTag  # clustering/trend/gap rule set, so results are reproducible
    as_of: date | None  # the newest month of data; trends are measured against it
    cards_considered: Count
    cards_unclustered: Count
    niches: list[Niche]
    gaps: list[Gap]
    notes: list[ShortText] = []  # data-quality limits the reader must see
