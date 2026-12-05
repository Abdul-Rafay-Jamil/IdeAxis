"""M7 Niche and Trend Analyst: ``POST /internal/analyze`` for M3 and M8, behind the internal token.

M7 reads knowledge-base cards (the M6 snapshot) and nothing else: no internet, no model, no
database. Every niche, series point and gap traces to card ids that M6 can resolve.
"""

from typing import Any

from fastapi import Depends, FastAPI

from services.analyst.analyzer import analyze_cards, select
from services.analyst.cards import CardSource, SnapshotCardSource
from services.analyst.settings import AnalystSettings
from shared.http import ApiError, ErrorEnvelope, create_service
from shared.internal import require_internal_token
from shared.schemas.analysis import AnalysisRequest, AnalysisResponse


def create_app(
    settings: AnalystSettings | None = None, *, source: CardSource | None = None
) -> FastAPI:
    settings = settings or AnalystSettings()  # type: ignore[call-arg]
    if source is None and settings.snapshot_dir is not None:
        source = SnapshotCardSource(settings.snapshot_dir)
    cache: dict[str, AnalysisResponse] = {}

    def full() -> AnalysisResponse:
        if source is None:
            raise ApiError(503, "no_knowledge_base_snapshot", {"Retry-After": "30"})
        if "full" not in cache:  # cards are immutable per snapshot, so analyse once
            cache["full"] = analyze_cards(list(source.cards()), source.snapshot_id)
        return cache["full"]

    async def ready() -> bool:
        return source is not None

    app = create_service("analyst", settings, readiness=ready)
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
