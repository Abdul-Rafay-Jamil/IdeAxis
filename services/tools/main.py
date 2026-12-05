"""M5 Tool Layer service, the only internet exit.

``POST /internal/fetch`` serves the scouts. ``POST /internal/inference`` (disabled unless
configured) serves M10's hosted fallback. No other module reaches the internet.
"""

from typing import Any, Literal

import httpx2
from fastapi import Depends, FastAPI
from pydantic import Field, SecretStr, field_validator
from pydantic_settings import SettingsConfigDict

from services.tools.connectors import CONNECTORS
from services.tools.fetcher import Fetcher, FetchError, FetchLimits, system_resolver
from services.tools.inference import HostedConfig, HostedInference, check_base_url
from shared.attempt_headers import attempt_headers
from shared.http import ApiError, ErrorEnvelope, ServiceSettings, create_service
from shared.internal import require_internal_token
from shared.schemas.inference import HostedIdentity, HostedInferenceRequest, HostedInferenceResponse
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
    # Hosted model for M10's fallback and benchmarks. All three must be set to enable it.
    inference_base_url: str | None = None
    inference_model: str | None = None
    inference_api_key: SecretStr | None = None
    inference_price_in_per_mtok: float = Field(default=0.0, ge=0, le=1000)
    inference_price_out_per_mtok: float = Field(default=0.0, ge=0, le=1000)
    inference_daily_requests: int = Field(default=200, ge=1, le=100_000)
    inference_max_tokens: int = Field(default=600, ge=16, le=8192)
    inference_reasoning_effort: Literal["none", "default", "low", "medium", "high"] | None = None
    inference_token_param: Literal["max_tokens", "max_completion_tokens"] = "max_tokens"
    inference_strict_schema: bool = True
    inference_response_format: Literal["json_schema", "json_object"] = "json_schema"
    inference_timeout_seconds: float = Field(default=60.0, gt=0, le=300)

    @field_validator("internal_token")
    @classmethod
    def check_secret_length(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 32:
            raise ValueError("the internal token must contain at least 32 characters")
        return value

    @field_validator("inference_base_url")
    @classmethod
    def check_inference_url(cls, value: str | None) -> str | None:
        return check_base_url(value) if value else None

    def hosted_config(self) -> HostedConfig | None:
        key = self.inference_api_key.get_secret_value() if self.inference_api_key else ""
        if not (self.inference_base_url and self.inference_model and key):
            return None
        return HostedConfig(
            base_url=self.inference_base_url,
            model=self.inference_model,
            api_key=key,
            price_in_per_mtok=self.inference_price_in_per_mtok,
            price_out_per_mtok=self.inference_price_out_per_mtok,
            daily_requests=self.inference_daily_requests,
            max_tokens=self.inference_max_tokens,
            timeout_seconds=self.inference_timeout_seconds,
            reasoning_effort=self.inference_reasoning_effort,
            token_param=self.inference_token_param,
            strict_schema=self.inference_strict_schema,
            response_format=self.inference_response_format,
        )


def create_app(
    settings: ToolSettings | None = None,
    *,
    fetcher: Fetcher | None = None,
    hosted: HostedInference | None = None,
) -> FastAPI:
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

    if hosted is None:
        if client is None:
            client = httpx2.AsyncClient(trust_env=False)
        hosted = HostedInference(client, settings.hosted_config(), system_resolver)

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
            headers = attempt_headers(exc.attempts)
            if exc.retry_after:
                headers["Retry-After"] = str(exc.retry_after)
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
            "inference": {**hosted.identity().model_dump(), "usage": hosted.usage()},
        }

    @app.get("/internal/inference/identity", dependencies=auth)
    async def inference_identity() -> HostedIdentity:
        return hosted.identity()

    @app.post(
        "/internal/inference",
        response_model=HostedInferenceResponse,
        dependencies=auth,
        responses=errors,
    )
    async def inference(request: HostedInferenceRequest) -> HostedInferenceResponse:
        try:
            return await hosted.complete(request)
        except FetchError as exc:
            headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
            raise ApiError(exc.status, exc.code, headers) from exc

    return app
