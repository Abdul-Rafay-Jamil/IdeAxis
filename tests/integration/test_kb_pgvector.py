"""M6 on real PostgreSQL with pgvector: migrations, full-text, vectors, filters, idempotency.

Requires a pgvector-enabled PostgreSQL (``pgvector/pgvector`` image in CI):

    IDEAXIS_TEST_KB_DATABASE_URL=postgresql+psycopg://user:pass@localhost:5432/ideaxis_test

The fixture embedder is used at 768 dimensions to match the schema. This verifies storage and
query behaviour, not semantic quality.
"""

import os
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from services.kb.embedding import EmbeddingMismatch, HashingEmbedder
from services.kb.ingest import Ingestor
from services.kb.pg_store import PgKnowledgeStore
from services.kb.retrieval import Retriever
from shared.schemas.kb import SearchFilters, SearchRequest
from tests.test_kb import CORPUS

URL = os.environ.get("IDEAXIS_TEST_KB_DATABASE_URL")
REQUIRED = os.environ.get("IDEAXIS_REQUIRE_INTEGRATION") == "1"
ROOT = Path(__file__).resolve().parents[2]

if not URL:
    if REQUIRED:
        raise RuntimeError("the pgvector integration database is required but not configured")
    pytest.skip("IDEAXIS_TEST_KB_DATABASE_URL is not configured", allow_module_level=True)


def kb_config() -> Config:
    config = Config(str(ROOT / "alembic_kb.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations_kb"))
    return config


def migrate(target: str, direction: str = "upgrade") -> None:
    assert URL is not None
    engine = create_engine(URL)
    with engine.begin() as connection:
        config = kb_config()
        config.attributes["connection"] = connection
        getattr(command, direction)(config, target)
    engine.dispose()


@pytest.fixture
def store() -> Iterator[PgKnowledgeStore]:
    assert URL is not None
    engine = create_engine(URL)
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA IF EXISTS kb CASCADE"))
    engine.dispose()
    migrate("head")
    pg = PgKnowledgeStore.from_url(URL)
    yield pg
    pg.dispose()


def test_kb_migrations_are_reversible_and_isolated_from_m2() -> None:
    assert URL is not None
    engine = create_engine(URL)
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA IF EXISTS kb CASCADE"))
        public_before = set(inspect(connection).get_table_names(schema="public"))
    migrate("head")
    with engine.connect() as connection:
        tables = set(inspect(connection).get_table_names(schema="kb"))
        version = connection.execute(text("SELECT version_num FROM kb.alembic_version")).scalar()
        public_after = set(inspect(connection).get_table_names(schema="public"))
    assert {"cards", "card_keys", "card_sources", "chunks", "ingestion_runs"} <= tables
    assert version == "kb0001" and public_after == public_before  # M2's tables untouched
    migrate("base", "downgrade")
    with engine.connect() as connection:
        assert set(inspect(connection).get_table_names(schema="kb")) == {"alembic_version"}
    engine.dispose()


def test_ingest_search_and_filters_on_pgvector(store: PgKnowledgeStore) -> None:
    embedder = HashingEmbedder(dimension=768)
    first = Ingestor(store, embedder).ingest(CORPUS)
    assert first.cards_added == 5 and first.sources_added == 1
    again = Ingestor(store, embedder).ingest(CORPUS)
    assert again.cards_added == 0 and again.chunks_written == 0 and again.duplicates == len(CORPUS)
    retriever = Retriever(store, embedder)
    for mode in ("keyword", "semantic", "hybrid", "hybrid_rerank"):
        response = retriever.search(SearchRequest(query="budget tracker expenses", mode=mode))
        assert response.items[0].title == "I built a budget tracker", mode
        for hit in response.items:
            assert store.chunks([hit.evidence_id])  # citations resolve
    by_source = retriever.search(
        SearchRequest(
            query="tracker flashcards budget chess habit invoices",
            filters=SearchFilters(sources=["devto"]),
            limit=20,
            mode="keyword",
        )
    )
    assert {h.source for h in by_source.items} == {"devto"}
    dated = retriever.search(
        SearchRequest(query="budget", filters=SearchFilters(published_after=date(2026, 1, 1)))
    )
    assert all(h.published_at and h.published_at >= date(2026, 1, 1) for h in dated.items)
    # Keyword mode: this test checks the SQL filters. The fixture hashing embedder cannot clear the
    # relevance floor of the reranked modes for a one-word query (the real model does).
    niche = retriever.search(
        SearchRequest(
            query="flashcards", filters=SearchFilters(niches=["education"]), mode="keyword"
        )
    )
    assert niche.items and all("education" in h.niche_tags for h in niche.items)
    flashy = retriever.search(SearchRequest(query="flashcards students", mode="keyword")).items[0]
    assert flashy.other_sources == ["hackernews"]


def test_keyword_search_ignores_tsquery_syntax(store: PgKnowledgeStore) -> None:
    embedder = HashingEmbedder(dimension=768)
    Ingestor(store, embedder).ingest(CORPUS)
    retriever = Retriever(store, embedder)
    for hostile in ["budget & | ! ( ) :*", "'; DROP TABLE kb.cards; --", "!!!"]:
        retriever.search(SearchRequest(query=hostile, mode="keyword"))
    assert store.coverage(30).cards == 5


def test_coverage_latest_and_model_guard(store: PgKnowledgeStore) -> None:
    Ingestor(store, HashingEmbedder(dimension=768)).ingest(CORPUS)
    coverage = store.coverage(30)
    assert coverage.cards == 5 and coverage.chunks >= 5
    assert coverage.embedding_model == "fixture-hashing@768"
    latest = store.latest_published("devto")
    assert latest is not None and latest.year == 2026
    with pytest.raises(EmbeddingMismatch):
        Ingestor(store, HashingEmbedder(dimension=64)).ingest(CORPUS[:1])
