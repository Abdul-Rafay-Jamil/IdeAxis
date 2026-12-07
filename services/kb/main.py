"""M6 Knowledge Base service (internal). Owns the ``kb`` schema and the one embedding model.

Startup loads the pinned model from local files in a background thread so liveness stays green
while readiness reports false until the model and the migrated schema are both available.
"""

import asyncio
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI
from pydantic import Field, SecretStr, field_validator
from pydantic_settings import SettingsConfigDict

from services.kb.embedding import Embedder, EmbeddingMismatch, FastEmbedEmbedder
from services.kb.ingest import Ingestor
from services.kb.post_eval import PostIngestionEvaluation
from services.kb.retrieval import RetrievalConfig, Retriever, to_hit
from services.kb.store import KnowledgeStore
from shared.http import ApiError, ErrorEnvelope, ServiceSettings, create_service
from shared.internal import require_internal_token
from shared.schemas.common import CitationId
from shared.schemas.discovery import EvidenceBatch, EvidenceBatchRequest
from shared.schemas.ideas import EvidenceItem
from shared.schemas.kb import (
    MAX_ANALYSIS_CARDS,
    MAX_CARD_MENTIONS,
    SOURCES,
    AnalysisCatalog,
    Coverage,
    IngestionReport,
    IngestRequest,
    SearchHit,
    SearchRequest,
    SearchResponse,
    Source,
)


class KbSettings(ServiceSettings):
    model_config = SettingsConfigDict(env_prefix="IDEAXIS_KB_", env_ignore_empty=True)

    internal_token: SecretStr
    database_url: SecretStr
    models_dir: Path = Path("/models")
    embed_threads: int = Field(default=2, ge=1, le=8)
    embed_batch: int = Field(default=16, ge=1, le=128)
    min_similarity: float = Field(default=0.55, ge=0, le=1)
    evaluation_reports_dir: Path | None = None
    evaluation_baselines_dir: Path = Path("/evaluation/baselines")
    evaluation_queries: Path = Path("/app/eval/retrieval/queries.human.yaml")
    evaluation_search_url: str = "http://127.0.0.1:8000"
    evaluation_timeout_seconds: int = Field(default=120, ge=1, le=300)
    stale_after_days: int = Field(default=30, ge=1, le=3650)

    @field_validator("internal_token")
    @classmethod
    def check_secret_length(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 32:
            raise ValueError("the internal token must contain at least 32 characters")
        return value


class KbRuntime:
    """Holds the store and, once loaded, the single shared embedder."""

    def __init__(self, store: KnowledgeStore, settings: KbSettings) -> None:
        self.store = store
        self.settings = settings
        self.embedder: Embedder | None = None
        self.load_error: str | None = None
        self._lock = threading.Lock()

    def load(self, factory: Any = None) -> None:
        with self._lock:
            if self.embedder is not None:
                return
            try:
                self.embedder = (factory or self._default_embedder)()
            except Exception as exc:  # reported through readiness, never silently replaced
                self.load_error = type(exc).__name__

    def _default_embedder(self) -> Embedder:
        return FastEmbedEmbedder(
            self.settings.models_dir,
            threads=self.settings.embed_threads,
            batch_size=self.settings.embed_batch,
        )

    def require(self) -> Embedder:
        if self.embedder is None:
            raise ApiError(503, "model_not_loaded")
        return self.embedder


def create_app(
    settings: KbSettings | None = None,
    *,
    store: KnowledgeStore | None = None,
    embedder: Embedder | None = None,
) -> FastAPI:
    settings = settings or KbSettings()  # type: ignore[call-arg]
    if store is None:
        from services.kb.pg_store import PgKnowledgeStore

        store = PgKnowledgeStore.from_url(settings.database_url.get_secret_value())
    runtime = KbRuntime(store, settings)
    if embedder is not None:
        runtime.embedder = embedder
    post_eval = (
        PostIngestionEvaluation(
            settings.evaluation_reports_dir,
            settings.evaluation_baselines_dir,
            settings.evaluation_queries,
            settings.evaluation_timeout_seconds,
            settings.stale_after_days,
            settings.database_url.get_secret_value(),
            settings.min_similarity,
            runtime_search=settings.evaluation_search_url,
            internal_token=settings.internal_token.get_secret_value(),
        )
        if settings.evaluation_reports_dir
        else None
    )
    config = RetrievalConfig(min_similarity=settings.min_similarity)

    async def start() -> None:
        if runtime.embedder is None:
            asyncio.get_running_loop().run_in_executor(None, runtime.load)

    async def ready() -> bool:
        return runtime.embedder is not None and await asyncio.to_thread(store.ready)

    async def close() -> None:
        if post_eval:
            post_eval.close()

    app = create_service("kb", settings, readiness=ready, on_startup=start, on_shutdown=close)
    auth = [Depends(require_internal_token(settings.internal_token.get_secret_value()))]
    errors: dict[int | str, dict[str, Any]] = {
        code: {"model": ErrorEnvelope} for code in (401, 404, 409, 422, 503)
    }

    @app.post(
        "/internal/search", response_model=SearchResponse, dependencies=auth, responses=errors
    )
    def search(request: SearchRequest) -> SearchResponse:
        try:
            return Retriever(store, runtime.require(), config).search(request)
        except EmbeddingMismatch as exc:
            raise ApiError(409, "embedding_model_mismatch") from exc

    @app.post(
        "/internal/ingest", response_model=IngestionReport, dependencies=auth, responses=errors
    )
    def ingest(request: IngestRequest) -> IngestionReport:
        try:
            report = Ingestor(store, runtime.require(), embed_batch=settings.embed_batch).ingest(
                request.records, request.trigger
            )
        except EmbeddingMismatch as exc:
            raise ApiError(409, "embedding_model_mismatch") from exc

        state = post_eval.trigger() if post_eval else "disabled"
        return report.model_copy(update={"evaluation": state})

    @app.get("/internal/analysis-cards", response_model=AnalysisCatalog, dependencies=auth)
    def analysis_catalog() -> AnalysisCatalog:
        cards = store.analysis_cards(MAX_ANALYSIS_CARDS + 1)
        if len(cards) > MAX_ANALYSIS_CARDS or any(
            len(card.mentions) > MAX_CARD_MENTIONS for card in cards
        ):
            raise ApiError(409, "analysis_catalog_limit")
        return AnalysisCatalog(cards=cards)

    @app.post("/internal/evidence-batch", response_model=EvidenceBatch, dependencies=auth)
    def evidence_batch(request: EvidenceBatchRequest) -> EvidenceBatch:
        now = datetime.now(UTC)
        hits = [to_hit(view, 0.0, {}) for view in store.chunks(list(dict.fromkeys(request.ids)))]
        return EvidenceBatch(
            items=[
                EvidenceItem(
                    evidence_id=hit.evidence_id,
                    card_id=hit.card_id,
                    quote=hit.quote,
                    source_title=hit.title,
                    url=hit.url,
                    source=hit.source,
                    retrieved_at=now,
                    independent_source_id=hit.card_id,
                )
                for hit in hits
            ]
        )

    @app.get("/internal/coverage", response_model=Coverage, dependencies=auth)
    def coverage() -> Coverage:
        return store.coverage(settings.stale_after_days)

    @app.get("/internal/sources/{source}/latest", dependencies=auth, responses=errors)
    def latest(source: str) -> dict[str, str | None]:
        if source not in SOURCES:
            raise ApiError(404, "unknown_source")
        value = store.latest_published(source)
        return {"source": source, "newest_published_at": value.isoformat() if value else None}

    @app.get(
        "/internal/evidence/{evidence_id}",
        response_model=SearchHit,
        dependencies=auth,
        responses=errors,
    )
    def evidence(evidence_id: CitationId) -> SearchHit:
        """Resolve a citation. Every id M6 returns must resolve here."""
        views = store.chunks([evidence_id])
        if not views:
            raise ApiError(404, "evidence_not_found")
        return to_hit(views[0], 0.0, {})

    return app


__all__ = ["KbSettings", "Source", "create_app"]
