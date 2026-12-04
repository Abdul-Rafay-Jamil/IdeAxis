"""M5 Tool Layer service: ``POST /internal/fetch`` for scouts, nothing else reaches out."""

from typing import Any

import httpx2
from fastapi import Depends, FastAPI
from pydantic import Field, SecretStr, field_validator
from pydantic_settings import SettingsConfigDict

from services.tools.connectors import CONNECTORS
from services.tools.fetcher import Fetcher, FetchError, FetchLimits
from shared.http import ApiError, ErrorEnvelope, ServiceSettings, create_service
from shared.internal import require_internal_token
from shared.schemas.kb import FetchRequest, FetchResponse

USER_AGENT = (
    "IdeAxis-StudentProject/1.0 (FAST-NUCES coursework; "
    "+https://github.com/Abdul-Rafay-Jamil/IdeAxis)"
)


class ToolSettings(ServiceSettings):
    model_config = SettingsConfigDict(env_prefix="IDEAXIS_TOOLS_", env_ignore_empty=True)

    internal_token: SecretStr
    # The optional GitHub token is read by the connector from IDEAXIS_TOOLS_GITHUB_TOKEN.
    timeout_seconds: float = Field(default=10.0, gt=0, le=30)
    max_response_bytes: int = Field(default=2_000_000, ge=10_000, le=10_000_000)
    attempts: int = Field(default=3, ge=1, le=5)

    @field_validator("internal_token")
    @classmethod
    def check_secret_length(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 32:
            raise ValueError("the internal token must contain at least 32 characters")
        return value


def create_app(settings: ToolSettings | None = None, *, fetcher: Fetcher | None = None) -> FastAPI:
    settings = settings or ToolSettings()  # type: ignore[call-arg]
    client: httpx2.AsyncClient | None = None
    if fetcher is None:
        client = httpx2.AsyncClient(trust_env=False)  # never route through an ambient proxy
        fetcher = Fetcher(
            client,
            user_agent=USER_AGENT,
            limits=FetchLimits(
                timeout_seconds=settings.timeout_seconds,
                max_bytes=settings.max_response_bytes,
                attempts=settings.attempts,
            ),
        )

    async def close() -> None:
        if client is not None:
            await client.aclose()

    app = create_service("tools", settings, on_shutdown=close)
    auth = [Depends(require_internal_token(settings.internal_token.get_secret_value()))]
    errors: dict[int | str, dict[str, Any]] = {
        code: {"model": ErrorEnvelope} for code in (400, 401, 403, 422, 429, 502, 503, 504)
    }

    @app.post("/internal/fetch", response_model=FetchResponse, dependencies=auth, responses=errors)
    async def fetch(request: FetchRequest) -> FetchResponse:
        try:
            return await fetcher.fetch(request)
        except FetchError as exc:
            headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
            raise ApiError(exc.status, exc.code, headers) from exc

    @app.get("/internal/sources", dependencies=auth)
    async def sources() -> dict[str, Any]:
        return {
            "user_agent": USER_AGENT,
            "sources": {
                name: {
                    "host": c.host,
                    "endpoints": sorted(c.endpoints),
                    "min_interval_seconds": c.min_interval_seconds,
                    "cache_ttl_seconds": c.cache_ttl_seconds,
                }
                for name, c in CONNECTORS.items()
            },
            "usage": fetcher.usage(),
        }

    return app
