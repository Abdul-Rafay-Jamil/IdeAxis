"""PostgreSQL implementation of the knowledge store: full-text search and pgvector.

Keyword search ORs the query's content words into a tsquery and ranks with ``ts_rank_cd`` over a
generated ``tsvector`` (GIN index). Semantic search orders by pgvector cosine distance (HNSW
index). Filters are applied in SQL on the card row in both paths.
"""

from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import Engine, create_engine, text

from services.kb.embedding import Vector
from services.kb.store import (
    CardRow,
    ChunkRow,
    ChunkView,
    Ranked,
    SourceRow,
    analysis_card,
    build_coverage,
    terms,
)
from shared.schemas.kb import (
    MAX_CARD_MENTIONS,
    AnalysisCard,
    Coverage,
    IngestionReport,
    SearchFilters,
    Source,
)

CARD_COLUMNS = (
    "c.id, c.name, c.summaries, c.tags, c.niche_tags, c.sources, c.primary_source, "
    "c.primary_url, c.project_url, c.published_at, c.first_fetched, c.last_fetched, "
    "c.content_hash"
)


def vector_literal(vector: Vector) -> str:
    return "[" + ",".join(f"{x:.7g}" for x in vector) + "]"


def parse_vector(value: Any) -> Vector:
    if isinstance(value, str):
        return [float(x) for x in value.strip("[]").split(",") if x]
    return [float(x) for x in value]


def _filter_sql(filters: SearchFilters, params: dict[str, Any]) -> str:
    clauses = []
    if filters.sources:
        clauses.append("c.sources && CAST(:f_sources AS text[])")
        params["f_sources"] = list(filters.sources)
    if filters.niches:
        clauses.append("c.niche_tags && CAST(:f_niches AS text[])")
        params["f_niches"] = list(filters.niches)
    if filters.published_after:
        clauses.append("c.published_at >= :f_after")
        params["f_after"] = filters.published_after
    if filters.published_before:
        clauses.append("c.published_at <= :f_before")
        params["f_before"] = filters.published_before
    return (" AND " + " AND ".join(clauses)) if clauses else ""


def _card(row: Any) -> CardRow:
    return CardRow(
        id=row.id,
        name=row.name,
        summaries=list(row.summaries),
        tags=list(row.tags),
        niche_tags=list(row.niche_tags),
        sources=list(row.sources),
        primary_source=row.primary_source,
        primary_url=row.primary_url,
        project_url=row.project_url,
        published_at=row.published_at,
        first_fetched=row.first_fetched,
        last_fetched=row.last_fetched,
        content_hash=row.content_hash,
    )


class PgKnowledgeStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    @classmethod
    def from_url(cls, url: str) -> "PgKnowledgeStore":
        return cls(create_engine(url, pool_pre_ping=True, pool_size=4, max_overflow=2))

    def dispose(self) -> None:
        self._engine.dispose()

    def ready(self) -> bool:
        try:
            with self._engine.connect() as conn:
                conn.execute(text("SELECT 1 FROM kb.alembic_version"))
            return True
        except Exception:
            return False

    def embedding_meta(self) -> tuple[str, int] | None:
        with self._engine.connect() as conn:
            row = conn.execute(text("SELECT model, dimension FROM kb.embedding_meta")).first()
        return (row.model, row.dimension) if row else None

    def set_embedding_meta(self, version: str, dimension: int) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO kb.embedding_meta (id, model, dimension) VALUES (1, :m, :d) "
                    "ON CONFLICT (id) DO NOTHING"
                ),
                {"m": version, "d": dimension},
            )

    def find_card(self, keys: Iterable[str]) -> str | None:
        with self._engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT card_id FROM kb.card_keys WHERE key = ANY(:keys) ORDER BY key LIMIT 1"
                ),
                {"keys": list(keys)},
            ).first()
        return row.card_id if row else None

    def get_card(self, card_id: str) -> CardRow | None:
        with self._engine.connect() as conn:
            row = conn.execute(
                text(f"SELECT {CARD_COLUMNS} FROM kb.cards c WHERE c.id = :id"), {"id": card_id}
            ).first()
        return _card(row) if row else None

    def analysis_cards(self, limit: int) -> list[AnalysisCard]:
        sql = text(f"""
            SELECT {CARD_COLUMNS}, first_chunk.id AS citation, ARRAY(
                SELECT (s.published_at AT TIME ZONE 'UTC')::date FROM kb.card_sources s
                WHERE s.card_id = c.id AND s.published_at IS NOT NULL
                ORDER BY s.published_at LIMIT :mentions
            ) AS dates
            FROM kb.cards c JOIN LATERAL (
                SELECT ch.id FROM kb.chunks ch WHERE ch.card_id = c.id ORDER BY ch.idx LIMIT 1
            ) first_chunk ON true
            ORDER BY c.id LIMIT :limit
        """)
        with self._engine.connect() as conn:
            return [
                analysis_card(_card(row), row.citation, row.dates)
                for row in conn.execute(sql, {"limit": limit, "mentions": MAX_CARD_MENTIONS + 1})
            ]

    def has_source(self, source_record_id: str) -> bool:
        with self._engine.connect() as conn:
            return (
                conn.execute(
                    text("SELECT 1 FROM kb.card_sources WHERE source_record_id = :id"),
                    {"id": source_record_id},
                ).first()
                is not None
            )

    def touch_source(self, source_record_id: str, fetched_at: datetime) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE kb.card_sources SET fetched_at = GREATEST(fetched_at, :t) "
                    "WHERE source_record_id = :id"
                ),
                {"t": fetched_at, "id": source_record_id},
            )
            conn.execute(
                text(
                    "UPDATE kb.cards SET last_fetched = GREATEST(last_fetched, :t) WHERE id = "
                    "(SELECT card_id FROM kb.card_sources WHERE source_record_id = :id)"
                ),
                {"t": fetched_at, "id": source_record_id},
            )

    def save_card(
        self,
        card: CardRow,
        keys: Iterable[str],
        sources: Sequence[SourceRow],
        chunks: Sequence[ChunkRow] | None,
    ) -> None:
        """Upsert one card with its keys, sources and (when changed) chunks atomically."""
        with self._engine.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO kb.cards (id, name, summaries, tags, niche_tags, sources,
                        primary_source, primary_url, project_url, published_at,
                        first_fetched, last_fetched, content_hash)
                    VALUES (:id, :name, :summaries, :tags, :niche_tags, :sources,
                        :primary_source, :primary_url, :project_url, :published_at,
                        :first_fetched, :last_fetched, :content_hash)
                    ON CONFLICT (id) DO UPDATE SET
                        summaries = EXCLUDED.summaries, tags = EXCLUDED.tags,
                        niche_tags = EXCLUDED.niche_tags, sources = EXCLUDED.sources,
                        published_at = EXCLUDED.published_at,
                        last_fetched = EXCLUDED.last_fetched,
                        content_hash = EXCLUDED.content_hash
                    """
                ),
                card.__dict__,
            )
            for key in keys:
                conn.execute(
                    text(
                        "INSERT INTO kb.card_keys (key, card_id) VALUES (:k, :c) "
                        "ON CONFLICT (key) DO NOTHING"
                    ),
                    {"k": key, "c": card.id},
                )
            for row in sources:
                conn.execute(
                    text(
                        """
                        INSERT INTO kb.card_sources (source_record_id, card_id, source, url,
                            published_at, fetched_at, score, license)
                        VALUES (:source_record_id, :card_id, :source, :url, :published_at,
                            :fetched_at, :score, :license)
                        ON CONFLICT (source_record_id) DO NOTHING
                        """
                    ),
                    row.__dict__,
                )
            if chunks is not None:
                conn.execute(text("DELETE FROM kb.chunks WHERE card_id = :c"), {"c": card.id})
                for chunk in chunks:
                    conn.execute(
                        text(
                            "INSERT INTO kb.chunks (id, card_id, idx, text, embedding, "
                            "embedding_model) VALUES (:id, :card_id, :idx, :text, "
                            "CAST(:embedding AS vector), :model)"
                        ),
                        {
                            "id": chunk.id,
                            "card_id": chunk.card_id,
                            "idx": chunk.index,
                            "text": chunk.text,
                            "embedding": vector_literal(chunk.embedding),
                            "model": chunk.embedding_model,
                        },
                    )

    def record_run(self, report: IngestionReport, trigger: str, started: datetime) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO kb.ingestion_runs (id, trigger, started_at, received, rejected,
                        duplicates, cards_added, cards_updated, sources_added, chunks_written,
                        embedding_model)
                    VALUES (:run_id, :trigger, :started, :received, :rejected, :duplicates,
                        :cards_added, :cards_updated, :sources_added, :chunks_written,
                        :embedding_model)
                    """
                ),
                {**report.model_dump(), "trigger": trigger, "started": started},
            )

    def keyword_search(self, query: str, filters: SearchFilters, k: int) -> Ranked:
        words = sorted(set(terms(query)))
        if not words:
            return []
        params: dict[str, Any] = {"q": " ".join(words), "k": k}
        # plainto_tsquery stems and escapes safely; replacing & with | gives OR semantics.
        sql = f"""
            WITH q AS (
                SELECT replace(plainto_tsquery('english', :q)::text, '&', '|')::tsquery AS tq
            )
            SELECT ch.id, ts_rank_cd(ch.tsv, q.tq) AS score
            FROM kb.chunks ch JOIN kb.cards c ON c.id = ch.card_id, q
            WHERE ch.tsv @@ q.tq {_filter_sql(filters, params)}
            ORDER BY score DESC, ch.id
            LIMIT :k
        """
        with self._engine.connect() as conn:
            if (
                conn.execute(
                    text("SELECT numnode(plainto_tsquery('english', :q))"), params
                ).scalar()
                == 0
            ):
                return []
            return [(r.id, float(r.score)) for r in conn.execute(text(sql), params)]

    def semantic_search(self, vector: Vector, filters: SearchFilters, k: int) -> Ranked:
        params: dict[str, Any] = {"v": vector_literal(vector), "k": k}
        sql = f"""
            SELECT ch.id, 1 - (ch.embedding <=> CAST(:v AS vector)) AS score
            FROM kb.chunks ch JOIN kb.cards c ON c.id = ch.card_id
            WHERE TRUE {_filter_sql(filters, params)}
            ORDER BY ch.embedding <=> CAST(:v AS vector), ch.id
            LIMIT :k
        """
        with self._engine.begin() as conn:
            conn.execute(text("SET LOCAL hnsw.ef_search = 100"))
            if params.keys() - {"v", "k"}:
                # Filters are applied after the index scan; keep scanning until k rows pass.
                conn.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
            return [(r.id, float(r.score)) for r in conn.execute(text(sql), params)]

    def chunks(self, ids: Sequence[str]) -> list[ChunkView]:
        if not ids:
            return []
        sql = f"""
            SELECT ch.id AS chunk_id, ch.card_id, ch.idx, ch.text, ch.embedding::text AS emb,
                   ch.embedding_model, {CARD_COLUMNS}
            FROM kb.chunks ch JOIN kb.cards c ON c.id = ch.card_id
            WHERE ch.id = ANY(:ids)
        """
        with self._engine.connect() as conn:
            rows = {r.chunk_id: r for r in conn.execute(text(sql), {"ids": list(ids)})}
        views = []
        for chunk_id in ids:
            r = rows.get(chunk_id)
            if r is not None:
                chunk = ChunkRow(
                    r.chunk_id, r.card_id, r.idx, r.text, parse_vector(r.emb), r.embedding_model
                )
                views.append(ChunkView(chunk, _card(r)))
        return views

    def coverage(self, stale_after_days: int) -> Coverage:
        with self._engine.connect() as conn:
            cards = [_card(r) for r in conn.execute(text(f"SELECT {CARD_COLUMNS} FROM kb.cards c"))]
            chunk_count = int(conn.execute(text("SELECT count(*) FROM kb.chunks")).scalar() or 0)
        meta = self.embedding_meta()
        return build_coverage(cards, chunk_count, stale_after_days, meta[0] if meta else None)

    def latest_published(self, source: Source) -> datetime | None:
        with self._engine.connect() as conn:
            value = conn.execute(
                text("SELECT max(published_at) FROM kb.card_sources WHERE source = :s"),
                {"s": source},
            ).scalar()
        return value if isinstance(value, datetime) else None
