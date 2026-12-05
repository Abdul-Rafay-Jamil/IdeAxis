"""M12 internal HTTP service. Only the M6 citation API is a network dependency."""

from typing import Annotated

import httpx2
from fastapi import Depends, FastAPI
from pydantic import Field, SecretStr, ValidationError
from pydantic_settings import SettingsConfigDict

from services.critic.review import review
from shared.http import ApiError, ServiceSettings, create_service
from shared.internal import HEADER, require_internal_token
from shared.schemas.critic import ReviewRequest, ReviewResponse
from shared.schemas.discovery import EvidenceBatch, EvidenceBatchRequest


class CriticSettings(ServiceSettings):
    model_config = SettingsConfigDict(env_prefix="IDEAXIS_CRITIC_", env_ignore_empty=True)

    internal_token: Annotated[SecretStr, Field(min_length=32)]
    kb_url: str = "http://kb:8000"
    kb_timeout_seconds: float = Field(default=8, gt=0, le=30)


def create_app(
    settings: CriticSettings | None = None,
    *,
    kb: httpx2.AsyncClient | None = None,
) -> FastAPI:
    settings = settings or CriticSettings()  # type: ignore[call-arg]
    token = settings.internal_token.get_secret_value()
    client = kb or httpx2.AsyncClient(
        base_url=settings.kb_url,
        timeout=settings.kb_timeout_seconds,
        trust_env=False,
    )

    async def close() -> None:
        if kb is None:
            await client.aclose()

    async def ready() -> bool:
        try:
            return (await client.get("/ready")).status_code == 200
        except httpx2.HTTPError:
            return False

    app = create_service("critic", settings, readiness=ready, on_shutdown=close)

    @app.post(
        "/check",
        response_model=ReviewResponse,
        dependencies=[Depends(require_internal_token(token))],
    )
    async def check(request: ReviewRequest) -> ReviewResponse:
        ids = list(dict.fromkeys(key for item in request.items for key in item.evidence_ids))
        if not ids:
            return review(request, [])
        body = EvidenceBatchRequest(ids=ids)
        try:
            response = await client.post(
                "/internal/evidence-batch",
                content=body.model_dump_json(),
                headers={HEADER: token, "Content-Type": "application/json"},
            )
            response.raise_for_status()
            batch = EvidenceBatch.model_validate_json(response.content)
        except (httpx2.HTTPError, ValidationError) as exc:
            raise ApiError(503, "critic_evidence_unavailable") from exc
        returned = {item.evidence_id for item in batch.items}
        if len(returned) != len(batch.items) or returned - set(ids):
            raise ApiError(502, "critic_invalid_evidence")
        return review(request, batch.items)

    return app
