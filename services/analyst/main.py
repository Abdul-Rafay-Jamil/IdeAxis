"""M7 Niche and Trend Analyst: ``POST /internal/analyze`` for M3 and M8, behind the internal token.

M7 reads the configured M6 catalog or a local snapshot. Every niche, series point and gap
traces to card IDs that M6 can resolve.
"""

from hashlib import sha256
from threading import Lock
from typing import Any

import httpx2
from fastapi import Depends, FastAPI
from pydantic import ValidationError

from services.analyst.analyzer import analyze_cards, select
from services.analyst.cards import CardSource, CardView, SnapshotCardSource
from services.analyst.settings import AnalystSettings
from shared.http import ApiError, ErrorEnvelope, create_service
from shared.internal import HEADER, require_internal_token
from shared.schemas.analysis import AnalysisRequest, AnalysisResponse
from shared.schemas.kb import AnalysisCatalog


def create_app(
    settings: AnalystSettings | None = None,
    *,
    source: CardSource | None = None,
    kb_client: httpx2.Client | None = None,
) -> FastAPI:
    settings = settings or AnalystSettings()  # type: ignore[call-arg]
    if source is None and settings.snapshot_dir is not None:
        source = SnapshotCardSource(settings.snapshot_dir)
    owned = source is None and kb_client is None and settings.kb_url is not None
    if owned:
        assert settings.kb_url is not None
        kb_client = httpx2.Client(
            base_url=settings.kb_url,
            timeout=settings.kb_timeout_seconds,
            trust_env=False,
        )
    cache: AnalysisResponse | None = None
    lock = Lock()
    headers = {HEADER: settings.internal_token.get_secret_value()}

    def full() -> AnalysisResponse:
        nonlocal cache
        if not lock.acquire(timeout=settings.kb_timeout_seconds):
            raise ApiError(503, "analysis_busy")
        try:
            if source is not None:
                if cache is None:
                    cache = analyze_cards(list(source.cards()), source.snapshot_id)
                return cache
            if kb_client is None:
                raise ApiError(503, "no_knowledge_base_snapshot")
            try:
                response = kb_client.get("/internal/analysis-cards", headers=headers)
                response.raise_for_status()
                catalog = AnalysisCatalog.model_validate_json(response.content)
            except (httpx2.HTTPError, ValidationError) as exc:
                raise ApiError(503, "knowledge_catalog_unavailable") from exc
            revision = "live:" + sha256(catalog.model_dump_json().encode()).hexdigest()[:24]
            if cache is None or cache.snapshot_id != revision:
                cache = analyze_cards(
                    [
                        CardView(
                            card.card_id,
                            card.evidence_id,
                            card.name,
                            card.summary,
                            tuple(card.tags),
                            tuple(card.taxonomy),
                            tuple(card.platforms),
                            tuple(card.mentions),
                        )
                        for card in catalog.cards
                    ],
                    revision,
                )
            return cache
        finally:
            lock.release()

    async def ready() -> bool:
        return source is not None or kb_client is not None

    async def close() -> None:
        if owned and kb_client is not None:
            kb_client.close()

    app = create_service("analyst", settings, readiness=ready, on_shutdown=close)
    auth = [Depends(require_internal_token(settings.internal_token.get_secret_value()))]
    errors: dict[int | str, dict[str, Any]] = {
        code: {"model": ErrorEnvelope} for code in (401, 422, 503)
    }

    @app.post(
        "/internal/analyze", response_model=AnalysisResponse, dependencies=auth, responses=errors
    )
    def analyze(request: AnalysisRequest) -> AnalysisResponse:
        result = select(full(), request)
        if request.niche is not None and not result.niches:
            raise ApiError(422, "unknown_niche")
        return result

    return app
