"""M9 Validation agents service: ``POST /internal/score`` for M3, behind the internal token.

M9 talks only to M10. It has no internet access and no model weights of its own.
"""

from typing import Any

import httpx2
from fastapi import Depends, FastAPI
from pydantic import ValidationError

from services.scorers.agents import (
    AGENTS,
    ModelClient,
    ModelOutputInvalid,
    ModelUnavailable,
    RequestMismatch,
    ScoringAgents,
)
from services.scorers.rubrics import load_rubrics
from services.scorers.settings import ScorerSettings
from shared.attempt_headers import attempt_headers, reported_attempts
from shared.http import ApiError, ErrorEnvelope, create_service
from shared.internal import HEADER, require_internal_token
from shared.schemas.inference import ModelScoreRequest, ModelScoreResponse
from shared.schemas.scoring import ScoringRequest, ScoringResponse


class HttpModelClient:
    """M10 over the authenticated internal API, with M10's error codes mapped to M9 errors."""

    def __init__(self, client: httpx2.AsyncClient, token: str, *, local_only: bool = False) -> None:
        self._client = client
        self._headers = {HEADER: token, "Content-Type": "application/json"}
        if local_only:
            self._headers["X-IdeAxis-Local-Only"] = "1"

    async def score(self, request: ModelScoreRequest) -> ModelScoreResponse:
        try:
            response = await self._client.post(
                "/internal/score", content=request.model_dump_json(), headers=self._headers
            )
        except httpx2.HTTPError as exc:
            raise ModelUnavailable("model service unreachable") from exc
        if response.status_code == 502:
            raise ModelOutputInvalid(
                "model output failed validation", reported_attempts(response.headers)
            )
        if response.status_code != 200:
            raise ModelUnavailable(
                f"model service status {response.status_code}", reported_attempts(response.headers)
            )
        try:
            return ModelScoreResponse.model_validate_json(response.content)
        except ValidationError as exc:
            raise ModelOutputInvalid("model service returned an invalid response") from exc

    async def identity(self) -> dict[str, Any] | None:
        try:
            response = await self._client.get("/internal/model", headers=self._headers)
        except httpx2.HTTPError:
            return None
        if response.status_code != 200:
            return None
        data: dict[str, Any] = response.json()
        return data

    async def ready(self) -> bool:
        try:
            return (await self._client.get("/ready")).status_code == 200
        except httpx2.HTTPError:
            return False


def create_app(
    settings: ScorerSettings | None = None, *, model: ModelClient | None = None
) -> FastAPI:
    settings = settings or ScorerSettings()  # type: ignore[call-arg]
    token = settings.internal_token.get_secret_value()
    rubrics = load_rubrics(settings.rubrics_dir)
    client: httpx2.AsyncClient | None = None
    http_model: HttpModelClient | None = model if isinstance(model, HttpModelClient) else None
    if model is None:
        client = httpx2.AsyncClient(
            base_url=settings.model_url, timeout=settings.model_timeout_seconds, trust_env=False
        )
        http_model = HttpModelClient(client, token)
        model = http_model
    agents = ScoringAgents(
        rubrics,
        model,
        max_evidence=settings.max_evidence,
        quote_chars=settings.quote_chars,
        allow_fallback=settings.allow_fallback,
        local_model=HttpModelClient(client, token, local_only=True)
        if client is not None
        else model,
        prompt_version=settings.prompt_version,
    )

    async def ready() -> bool:
        return True if http_model is None else await http_model.ready()

    async def close() -> None:
        if client is not None:
            await client.aclose()

    app = create_service("scorers", settings, readiness=ready, on_shutdown=close)
    auth = [Depends(require_internal_token(token))]
    errors: dict[int | str, dict[str, Any]] = {
        code: {"model": ErrorEnvelope} for code in (401, 409, 422, 502, 503)
    }

    @app.post(
        "/internal/score", response_model=ScoringResponse, dependencies=auth, responses=errors
    )
    async def score(request: ScoringRequest) -> ScoringResponse:
        try:
            return await agents.score(request)
        except RequestMismatch as exc:
            raise ApiError(409, "scoring_request_mismatch") from exc
        except ModelUnavailable as exc:
            raise ApiError(
                503, "model_unavailable", {"Retry-After": "5", **attempt_headers(exc.attempts)}
            ) from exc
        except ModelOutputInvalid as exc:
            raise ApiError(502, "model_output_invalid", attempt_headers(exc.attempts)) from exc

    @app.get("/internal/agents", dependencies=auth, responses=errors)
    async def describe() -> dict[str, Any]:
        model_info = await http_model.identity() if http_model is not None else None
        return {
            "rubrics_version": rubrics.set_version,
            "rubrics": {d.value: r.version for d, r in rubrics.rubrics.items()},
            "agents": {name: [d.value for d in spec.dimensions] for name, spec in AGENTS.items()},
            "model": model_info,
        }

    return app
