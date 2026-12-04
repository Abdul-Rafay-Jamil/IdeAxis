"""Knowledge-base tables: cards, identity keys, platform sources, chunks with vectors, runs.

Revision ID: kb0001
Revises:
Create Date: 2026-12-02
"""

from collections.abc import Sequence

from alembic import op

revision: str = "kb0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DIMENSION = 768  # BAAI/bge-base-en-v1.5; a different model needs a new revision


STATEMENTS = [
    "CREATE EXTENSION IF NOT EXISTS vector",
    """
        CREATE TABLE kb.embedding_meta (
            id smallint PRIMARY KEY CHECK (id = 1),
            model text NOT NULL,
            dimension integer NOT NULL
        );
        CREATE TABLE kb.cards (
            id text PRIMARY KEY,
            name text NOT NULL,
            summaries text[] NOT NULL DEFAULT '{}',
            tags text[] NOT NULL DEFAULT '{}',
            niche_tags text[] NOT NULL DEFAULT '{}',
            sources text[] NOT NULL,
            primary_source text NOT NULL,
            primary_url text NOT NULL,
            project_url text,
            published_at date,
            first_fetched timestamptz NOT NULL,
            last_fetched timestamptz NOT NULL,
            content_hash text NOT NULL
        );
        CREATE INDEX cards_published_idx ON kb.cards (published_at);
        CREATE INDEX cards_sources_idx ON kb.cards USING gin (sources);
        CREATE INDEX cards_niches_idx ON kb.cards USING gin (niche_tags);
        CREATE TABLE kb.card_keys (
            key text PRIMARY KEY,
            card_id text NOT NULL REFERENCES kb.cards (id) ON DELETE CASCADE
        );
        CREATE TABLE kb.card_sources (
            source_record_id text PRIMARY KEY,
            card_id text NOT NULL REFERENCES kb.cards (id) ON DELETE CASCADE,
            source text NOT NULL,
            url text NOT NULL,
            published_at timestamptz,
            fetched_at timestamptz NOT NULL,
            score integer,
            license text
        );
        CREATE INDEX card_sources_card_idx ON kb.card_sources (card_id);
        CREATE INDEX card_sources_latest_idx ON kb.card_sources (source, published_at);
    """,
    f"""
        CREATE TABLE kb.chunks (
            id text PRIMARY KEY,
            card_id text NOT NULL REFERENCES kb.cards (id) ON DELETE CASCADE,
            idx integer NOT NULL,
            text text NOT NULL,
            tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED,
            embedding vector({DIMENSION}) NOT NULL,
            embedding_model text NOT NULL,
            UNIQUE (card_id, idx)
        );
        CREATE INDEX chunks_tsv_idx ON kb.chunks USING gin (tsv);
        CREATE INDEX chunks_embedding_idx ON kb.chunks USING hnsw (embedding vector_cosine_ops);
        CREATE TABLE kb.ingestion_runs (
            id text PRIMARY KEY,
            trigger text NOT NULL,
            started_at timestamptz NOT NULL,
            finished_at timestamptz NOT NULL DEFAULT now(),
            received integer NOT NULL,
            rejected integer NOT NULL,
            duplicates integer NOT NULL,
            cards_added integer NOT NULL,
            cards_updated integer NOT NULL,
            sources_added integer NOT NULL,
            chunks_written integer NOT NULL,
            embedding_model text NOT NULL
        );
    """,
]


def upgrade() -> None:
    # One statement per call: psycopg's extended protocol rejects multi-statement strings.
    for block in STATEMENTS:
        for statement in block.split(";"):
            if statement.strip():
                op.execute(statement)


def downgrade() -> None:
    op.execute(
        "DROP TABLE kb.ingestion_runs, kb.chunks, kb.card_sources, kb.card_keys, kb.cards, "
        "kb.embedding_meta"
    )
