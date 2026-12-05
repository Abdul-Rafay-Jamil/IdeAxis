"""M8 Idea Generator: ``POST /internal/ideate`` for M3, behind the internal token.

M8 receives gaps (M7) and evidence (M6) from its caller, runs a bounded debate and returns the
surviving ideas with their citations. It has no internet route and no database. With
``roles=hosted`` it reaches a chat model only through M5; the default needs no model at all.
"""

from typing import Any

import httpx2
from fastapi import Depends, FastAPI

from services.ideation.debate import run_debate
from services.ideation.hosted import HostedRoles, M5Completer
from services.ideation.roles import ModelUnavailable, RoleModel
from services.ideation.rules import RuleRoles
from services.ideation.settings import IdeationSettings
from shared.http import ApiError, ErrorEnvelope, create_service
from shared.internal import require_internal_token
from shared.schemas.ideation import IdeationRequest, IdeationResponse


def create_app(
    settings: IdeationSettings | None = None,
    *,
    hosted: HostedRoles | None = None,
) -> FastAPI:
    settings = settings or IdeationSettings()  # type: ignore[call-arg]
    token = settings.internal_token.get_secret_value()
    client: httpx2.AsyncClient | None = None
    if hosted is None and settings.roles == "hosted":
        client = httpx2.AsyncClient(
            base_url=settings.tools_url, timeout=settings.model_timeout_seconds, trust_env=False
        )

    def new_roles() -> RoleModel:
        """A fresh role set per run, so call counts and budgets never leak between runs."""
        if hosted is not None:
            return hosted
        if client is not None:
            return HostedRoles(
                M5Completer(client, token),
                max_calls=settings.max_model_calls,
                max_tokens=settings.max_tokens_per_call,
            )
        return RuleRoles()

    async def close() -> None:
        if client is not None:
            await client.aclose()

    app = create_service("ideation", settings, on_shutdown=close)
    auth = [Depends(require_internal_token(token))]
    errors: dict[int | str, dict[str, Any]] = {
        code: {"model": ErrorEnvelope} for code in (401, 422, 503)
    }

    @app.post(
        "/internal/ideate", response_model=IdeationResponse, dependencies=auth, responses=errors
    )
    async def ideate(request: IdeationRequest) -> IdeationResponse:
        try:
            roles = RuleRoles() if request.deterministic_only else new_roles()
            return await run_debate(request, roles)
        except ModelUnavailable as exc:
            raise ApiError(503, "model_unavailable", {"Retry-After": "30"}) from exc

    return app
