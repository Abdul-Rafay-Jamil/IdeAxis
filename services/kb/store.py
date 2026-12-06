"""Knowledge-base storage port, plus an in-memory implementation.

``PgKnowledgeStore`` (PostgreSQL full-text search + pgvector) is the deployed implementation.
``MemoryKnowledgeStore`` keeps the same behaviour contract for offline tests and runs keyword
search with BM25 and semantic search with exact cosine similarity.
"""

import math
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from typing import Protocol

from services.kb.embedding import Vector, cosine
from shared.schemas.kb import (
    MAX_CARD_MENTIONS,
    AnalysisCard,
    Coverage,
    IngestionReport,
    SearchFilters,
    Source,
)


@dataclass
class CardRow:
    id: str
    name: str
    summaries: list[str]
    tags: list[str]
    niche_tags: list[str]
    sources: list[Source]
    primary_source: Source
    primary_url: str
    project_url: str | None
    published_at: date | None
    first_fetched: datetime
    last_fetched: datetime
    content_hash: str


@dataclass
class SourceRow:
    source_record_id: str
    card_id: str
    source: Source
    url: str
    published_at: datetime | None
    fetched_at: datetime
    score: int | None
    license: str | None


@dataclass
class ChunkRow:
    id: str  # "<card_id>#c<index>", also the evidence id
    card_id: str
    index: int
    text: str
    embedding: Vector
    embedding_model: str


@dataclass
class ChunkView:
    """A chunk joined with the card fields retrieval needs."""

    chunk: ChunkRow
    card: CardRow


Ranked = list[tuple[str, float]]  # (chunk id, score), best first


def analysis_card(card: CardRow, evidence_id: str, dates: list[date]) -> AnalysisCard:
    return AnalysisCard(
        card_id=card.id,
        evidence_id=evidence_id,
        name=card.name,
        summary=" ".join(card.summaries),
        tags=card.tags,
        taxonomy=card.niche_tags,
        platforms=sorted(set(card.sources)),
        mentions=sorted(dates) or ([card.published_at] if card.published_at else []),
    )


class KnowledgeStore(Protocol):
    def embedding_meta(self) -> tuple[str, int] | None: ...
    def set_embedding_meta(self, version: str, dimension: int) -> None: ...
    def find_card(self, keys: Iterable[str]) -> str | None: ...
    def get_card(self, card_id: str) -> CardRow | None: ...
    def analysis_cards(self, limit: int) -> list[AnalysisCard]: ...
    def has_source(self, source_record_id: str) -> bool: ...
    def touch_source(self, source_record_id: str, fetched_at: datetime) -> None: ...
    def save_card(
        self, card: CardRow, keys: Iterable[str], sources: Sequence[SourceRow],
        chunks: Sequence[ChunkRow] | None,
    ) -> None: ...  # fmt: skip
    def record_run(self, report: IngestionReport, trigger: str, started: datetime) -> None: ...
    def keyword_search(self, query: str, filters: SearchFilters, k: int) -> Ranked: ...
    def semantic_search(self, vector: Vector, filters: SearchFilters, k: int) -> Ranked: ...
    def chunks(self, ids: Sequence[str]) -> list[ChunkView]: ...
    def coverage(self, stale_after_days: int) -> Coverage: ...
    def latest_published(self, source: Source) -> datetime | None: ...
    def ready(self) -> bool: ...


STOPWORDS = frozenset(
    "a an and are as at be by for from has have i in is it its of on or that the this to was "
    "were will with my our your you we they app apps tool tools using use built build show "
    "simple new open source me help want need looking find like make way thing things get "
    "do does can how what which who about into just so more best good really very all one some "
    "any there their them it's im i'm".split()
)
_TOKEN = re.compile(r"[a-z0-9][a-z0-9+#]*")


def terms(text: str) -> list[str]:
    """Lower-cased content words, used by BM25, the reranker and the Postgres tsquery."""
    return [t for t in _TOKEN.findall(text.lower()) if t not in STOPWORDS and len(t) > 1]


_SUFFIXES = ("ings", "ing", "ions", "ion", "ers", "er", "ies", "ed", "ly", "s")


def stem(word: str) -> str:
    """A small deterministic suffix stripper so "tracking", "tracker" and "tracks" meet.

    PostgreSQL stems with Snowball itself; this keeps the in-memory store and the reranker's
    term coverage close to that behaviour without another dependency.
    """
    if word.endswith("ss"):
        return word
    for suffix in _SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            return word[: -len(suffix)]
    return word


def stems(text: str) -> list[str]:
    return [stem(t) for t in terms(text)]


def matches(card: CardRow, filters: SearchFilters) -> bool:
    if filters.sources and not set(filters.sources) & set(card.sources):
        return False
    if filters.niches and not set(filters.niches) & set(card.niche_tags):
        return False
    if filters.published_after or filters.published_before:
        if card.published_at is None:
            return False
        if filters.published_after and card.published_at < filters.published_after:
            return False
        if filters.published_before and card.published_at > filters.published_before:
            return False
    return True


@dataclass
class MemoryKnowledgeStore:
    cards: dict[str, CardRow] = field(default_factory=dict)
    keys: dict[str, str] = field(default_factory=dict)
    sources: dict[str, SourceRow] = field(default_factory=dict)
    chunk_rows: dict[str, ChunkRow] = field(default_factory=dict)
    runs: list[tuple[IngestionReport, str, datetime]] = field(default_factory=list)
    meta: tuple[str, int] | None = None

    def embedding_meta(self) -> tuple[str, int] | None:
        return self.meta

    def set_embedding_meta(self, version: str, dimension: int) -> None:
        self.meta = (version, dimension)

    def find_card(self, keys: Iterable[str]) -> str | None:
        for key in keys:
            if key in self.keys:
                return self.keys[key]
        return None

    def get_card(self, card_id: str) -> CardRow | None:
        card = self.cards.get(card_id)
        return replace(card) if card else None

    def has_source(self, source_record_id: str) -> bool:
        return source_record_id in self.sources

    def touch_source(self, source_record_id: str, fetched_at: datetime) -> None:
        row = self.sources[source_record_id]
        row.fetched_at = max(row.fetched_at, fetched_at)
        card = self.cards[row.card_id]
        card.last_fetched = max(card.last_fetched, fetched_at)

    def save_card(
        self,
        card: CardRow,
        keys: Iterable[str],
        sources: Sequence[SourceRow],
        chunks: Sequence[ChunkRow] | None,
    ) -> None:
        self.cards[card.id] = replace(card)
        for key in keys:
            self.keys.setdefault(key, card.id)
        for row in sources:
            self.sources[row.source_record_id] = replace(row)
        if chunks is not None:
            for chunk_id in [c for c, row in self.chunk_rows.items() if row.card_id == card.id]:
                del self.chunk_rows[chunk_id]
            for chunk in chunks:
                self.chunk_rows[chunk.id] = chunk

    def record_run(self, report: IngestionReport, trigger: str, started: datetime) -> None:
        self.runs.append((report, trigger, started))

    def analysis_cards(self, limit: int) -> list[AnalysisCard]:
        first: dict[str, str] = {}
        for chunk in sorted(self.chunk_rows.values(), key=lambda row: row.index):
            first.setdefault(chunk.card_id, chunk.id)
        ids = sorted(first)[:limit]
        dates: dict[str, list[date]] = {card_id: [] for card_id in ids}
        for source in self.sources.values():
            stamps = dates.get(source.card_id)
            if stamps is not None and source.published_at and len(stamps) <= MAX_CARD_MENTIONS:
                stamps.append(source.published_at.date())
        return [analysis_card(self.cards[key], first[key], dates[key]) for key in ids]

    def _candidates(self, filters: SearchFilters) -> list[ChunkRow]:
        return [c for c in self.chunk_rows.values() if matches(self.cards[c.card_id], filters)]

    def keyword_search(self, query: str, filters: SearchFilters, k: int) -> Ranked:
        query_terms = set(stems(query))
        rows = self._candidates(filters)
        if not query_terms or not rows:
            return []
        docs = {row.id: Counter(stems(row.text)) for row in rows}
        average = sum(sum(d.values()) for d in docs.values()) / len(docs) or 1.0
        frequency = Counter(t for d in docs.values() for t in set(d) & query_terms)
        scored = []
        for chunk_id, doc in docs.items():
            length = sum(doc.values())
            score = 0.0
            for term in query_terms & set(doc):
                idf = math.log(1 + (len(docs) - frequency[term] + 0.5) / (frequency[term] + 0.5))
                tf = doc[term]
                score += idf * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * length / average))
            if score > 0:
                scored.append((chunk_id, score))
        return sorted(scored, key=lambda item: (-item[1], item[0]))[:k]

    def semantic_search(self, vector: Vector, filters: SearchFilters, k: int) -> Ranked:
        rows = self._candidates(filters)
        try:  # numpy ships with the embedding runtime; plain Python keeps tests dependency-free
            import numpy as np
        except ImportError:
            scored = [(row.id, cosine(vector, row.embedding)) for row in rows]
        else:
            if not rows:
                return []
            matrix = np.asarray([row.embedding for row in rows], dtype=np.float32)
            query = np.asarray(vector, dtype=np.float32)
            norms = np.linalg.norm(matrix, axis=1) * (np.linalg.norm(query) or 1.0)
            values = (matrix @ query) / np.where(norms == 0, 1.0, norms)
            scored = [(row.id, float(v)) for row, v in zip(rows, values, strict=True)]
        return sorted(scored, key=lambda item: (-item[1], item[0]))[:k]

    def chunks(self, ids: Sequence[str]) -> list[ChunkView]:
        views = []
        for chunk_id in ids:
            row = self.chunk_rows.get(chunk_id)
            if row is not None:
                views.append(ChunkView(row, self.cards[row.card_id]))
        return views

    def coverage(self, stale_after_days: int) -> Coverage:
        return build_coverage(
            list(self.cards.values()),
            len(self.chunk_rows),
            stale_after_days,
            self.meta[0] if self.meta else None,
        )

    def latest_published(self, source: Source) -> datetime | None:
        stamps = [
            r.published_at for r in self.sources.values() if r.source == source and r.published_at
        ]
        return max(stamps) if stamps else None

    def ready(self) -> bool:
        return True


def build_coverage(
    cards: Sequence[CardRow], chunk_count: int, stale_after_days: int, model: str | None
) -> Coverage:
    by_source: Counter[str] = Counter()
    for card in cards:
        by_source.update(card.sources)
    published = [c.published_at for c in cards if c.published_at]
    fetched = [c.last_fetched for c in cards]
    cutoff = datetime.now(UTC) - timedelta(days=stale_after_days)
    return Coverage(
        cards=len(cards),
        niches=len({tag for card in cards for tag in card.niche_tags}),
        chunks=chunk_count,
        cards_by_source=dict(sorted(by_source.items())),
        newest_published=max(published) if published else None,
        oldest_published=min(published) if published else None,
        last_fetched=max(fetched) if fetched else None,
        stale_cards=sum(1 for c in cards if c.last_fetched < cutoff),
        stale_after_days=stale_after_days,
        embedding_model=model,
    )
