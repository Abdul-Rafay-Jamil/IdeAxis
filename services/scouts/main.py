"""M4 Scout service (internal): on-demand scouting. Scheduled scouting runs as CronJobs.

``POST /internal/scout/run`` collects through M5 and ingests through M6 within a small budget,
so M3 can ask for fresh evidence about an idea the knowledge base does not cover yet.
"""

from typing import Any

import httpx2
from fastapi import Depends, FastAPI
from pydantic import Field, SecretStr, field_validator
from pydantic_settings import SettingsConfigDict

from services.scouts.adapters import Cursor, build_scout
from services.scouts.runner import HttpKbSink, HttpToolClient, RecordSink, ToolClient, run_scout
from shared.http import ApiError, ErrorEnvelope, ServiceSettings, create_service
from shared.internal import require_internal_token
from shared.schemas.kb import ScoutRunReport, ScoutRunRequest

SEARCHABLE = {"hackernews", "github"}  # DEV.to's public API has no full-text search


class ScoutSettings(ServiceSettings):
    model_config = SettingsConfigDict(env_prefix="IDEAXIS_SCOUTS_", env_ignore_empty=True)

    internal_token: SecretStr
    tools_url: str = "http://tools:8000"
    kb_url: str = "http://kb:8000"
    on_demand_max_records: int = Field(default=50, ge=1, le=200)
    timeout_seconds: float = Field(default=60.0, gt=0, le=300)

    @field_validator("internal_token")
    @classmethod
    def check_secret_length(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 32:
            raise ValueError("the internal token must contain at least 32 characters")
        return value


def create_app(
    settings: ScoutSettings | None = None,
    *,
    tools: ToolClient | None = None,
    sink: RecordSink | None = None,
) -> FastAPI:
    settings = settings or ScoutSettings()  # type: ignore[call-arg]
    token = settings.internal_token.get_secret_value()
    clients: list[httpx2.AsyncClient] = []
    if tools is None:
        http = httpx2.AsyncClient(base_url=settings.tools_url, timeout=settings.timeout_seconds)
        clients.append(http)
        tools = HttpToolClient(http, token)
    if sink is None:
        kb = httpx2.AsyncClient(base_url=settings.kb_url, timeout=settings.timeout_seconds * 5)
        clients.append(kb)
        sink = HttpKbSink(kb, token)

    async def close() -> None:
        for client in clients:
            await client.aclose()

    app = create_service("scouts", settings, on_shutdown=close)
    auth = [Depends(require_internal_token(token))]
    errors: dict[int | str, dict[str, Any]] = {c: {"model": ErrorEnvelope} for c in (401, 422)}

    @app.post(
        "/internal/scout/run", response_model=ScoutRunReport, dependencies=auth, responses=errors
    )
    async def run(request: ScoutRunRequest) -> ScoutRunReport:
        if request.query and request.source not in SEARCHABLE:
            raise ApiError(422, "query_not_supported")
        assert tools is not None and sink is not None
        return await run_scout(
            build_scout(request.source),
            tools,
            sink,
            cursor=Cursor(query=request.query),
            max_records=min(request.max_records, settings.on_demand_max_records),
            trigger="on_demand",
            page_limit=request.page_limit,
        )

    return app
