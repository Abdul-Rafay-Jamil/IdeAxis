"""M10 Scoring Model service: ``POST /internal/score`` (Guide section 3), behind the internal token.

M10 never reaches the internet. The local runtime is the llama.cpp server in the same pod; a
hosted model is reached only through M5.
"""

from typing import Annotated, Any

import httpx2
from fastapi import Depends, FastAPI, Header

from services.model.providers import FixtureProvider, HostedProvider, LlamaCppProvider, Provider
from services.model.service import (
    Busy,
    InputTooLarge,
    Limits,
    OutputInvalid,
    ScoringService,
    Unavailable,
)
from services.model.settings import ModelSettings, load_manifest_entry
from shared.attempt_headers import attempt_headers
from shared.http import ApiError, ErrorEnvelope, create_service
from shared.internal import require_internal_token
from shared.schemas.inference import ModelIdentity, ModelScoreRequest, ModelScoreResponse

RUNTIME = "llama.cpp server b12973"


def create_app(
    settings: ModelSettings | None = None,
    *,
    primary: Provider | None = None,
    fallback: Provider | None = None,
) -> FastAPI:
    settings = settings or ModelSettings()  # type: ignore[call-arg]
    token = settings.internal_token.get_secret_value()
    clients: list[httpx2.AsyncClient] = []
    hosted: HostedProvider | None = None

    def tools_client() -> httpx2.AsyncClient:
        client = httpx2.AsyncClient(
            base_url=settings.tools_url,
            timeout=settings.hosted_timeout_seconds,
            trust_env=False,
        )
        clients.append(client)
        return client

    if primary is None:
        if settings.provider == "fixture":
            primary = FixtureProvider()
        elif settings.provider == "hosted":
            hosted = HostedProvider(tools_client(), token)
            primary = hosted
        else:
            runtime = httpx2.AsyncClient(
                base_url=settings.runtime_url,
                timeout=settings.generation_timeout_seconds,
                trust_env=False,
            )
            clients.append(runtime)
            entry = load_manifest_entry(settings.manifest_path, settings.model_id)
            primary = LlamaCppProvider(runtime, settings.model_id, entry, RUNTIME)
    if fallback is None and settings.fallback == "hosted":
        hosted = HostedProvider(tools_client(), token)
        fallback = hosted
    service = ScoringService(
        primary,
        Limits(
            max_concurrency=settings.max_concurrency,
            max_queue=settings.max_queue,
            queue_timeout_seconds=settings.queue_timeout_seconds,
            generation_timeout_seconds=settings.generation_timeout_seconds,
            max_input_chars=settings.max_input_chars,
            max_output_tokens=settings.max_output_tokens,
        ),
        fallback=fallback,
        fallback_on_unavailable=settings.fallback_on_unavailable,
        prompt_version=settings.prompt_version,
    )

    async def startup() -> None:
        if hosted is not None:
            await hosted.refresh()  # identity only; readiness re-checks

    async def shutdown() -> None:
        for client in clients:
            await client.aclose()

    app = create_service(
        "model",
        settings,
        readiness=primary.ready,
        on_startup=startup,
        on_shutdown=shutdown,
    )
    app.state.scoring = service
    auth = [Depends(require_internal_token(token))]
    errors: dict[int | str, dict[str, Any]] = {
        code: {"model": ErrorEnvelope} for code in (401, 413, 422, 502, 503)
    }

    @app.post(
        "/internal/score", response_model=ModelScoreResponse, dependencies=auth, responses=errors
    )
    async def score(
        request: ModelScoreRequest,
        local_only: Annotated[bool, Header(alias="X-IdeAxis-Local-Only")] = False,
    ) -> ModelScoreResponse:
        if local_only and primary.identity.kind == "hosted":
            raise ApiError(503, "local_model_required")
        if local_only:
            request = request.model_copy(update={"allow_fallback": False})
        try:
            return await service.score(request)
        except InputTooLarge as exc:
            raise ApiError(413, "input_too_large") from exc
        except Busy as exc:
            raise ApiError(503, "model_busy", {"Retry-After": "5"}) from exc
        except Unavailable as exc:
            raise ApiError(503, "model_unavailable", attempt_headers(exc.attempts)) from exc
        except OutputInvalid as exc:
            raise ApiError(502, "model_output_invalid", attempt_headers(exc.attempts)) from exc

    @app.get("/internal/model", dependencies=auth, responses=errors)
    async def identity() -> dict[str, Any]:
        model: ModelIdentity = service.primary.identity
        return {
            "model": model.model_dump(mode="json"),
            "prompt_version": settings.prompt_version,
            "fallback": settings.fallback,
            "fallback_on_unavailable": settings.fallback_on_unavailable,
            "max_concurrency": settings.max_concurrency,
            "max_queue": settings.max_queue,
            "stats": dict(service.stats),
        }

    return app
