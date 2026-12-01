"""Open the knowledge base for scripts: PostgreSQL when configured, else the snapshot in memory.

The in-memory path needs no database, so demos and evaluation run on a laptop without Docker.
Both paths use the same pinned real embedder; fixture embeddings are never used here.
"""

import os
from pathlib import Path

from services.kb.embedding import FastEmbedEmbedder
from services.kb.retrieval import RetrievalConfig, Retriever
from services.kb.snapshot import load_into
from services.kb.store import KnowledgeStore, MemoryKnowledgeStore

DEFAULT_SNAPSHOT = Path(
    os.environ.get("IDEAXIS_SNAPSHOT_DIR", "E:/ideaxis-artifacts/data/snapshot")
)
DEFAULT_MODELS = Path(os.environ.get("IDEAXIS_KB_MODELS_DIR", "E:/ideaxis-artifacts/models"))


def open_knowledge_base(
    snapshot: Path = DEFAULT_SNAPSHOT,
    models: Path = DEFAULT_MODELS,
    config: RetrievalConfig | None = None,
) -> tuple[Retriever, KnowledgeStore, str]:
    embedder = FastEmbedEmbedder(models, threads=2)
    url = os.environ.get("IDEAXIS_KB_DATABASE_URL")
    store: KnowledgeStore
    if url:
        from services.kb.pg_store import PgKnowledgeStore

        store = PgKnowledgeStore.from_url(url)
        backend = "postgresql+pgvector"
    else:
        memory = MemoryKnowledgeStore()
        load_into(memory, snapshot, expected_model=embedder.version)
        store = memory
        backend = "memory (BM25 + exact cosine) from snapshot"
    return Retriever(store, embedder, config), store, backend
