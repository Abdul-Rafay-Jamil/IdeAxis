"""M3 FastAPI entry point: internal run execution API."""

import asyncio

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.responses import JSONResponse

from services.orchestrator.container import OrchestratorContainer, build_orchestrator_container
from services.orchestrator.http_store import HttpRunStore
from services.orchestrator.ports import TransientError
from services.orchestrator.settings import OrchestratorSettings
from shared.errors import DomainError
from shared.http import ApiError, ErrorEnvelope, create_service, error_response
from shared.internal import require_internal_token
from shared.schemas.common import Identifier
from shared.schemas.internal import ExecuteAccepted
from shared.schemas.verdict import Verdict
from shared.schemas.verdict_analysis import WhatIfResult

__all__ = ["OrchestratorSettings", "create_app"]


def create_app(
    settings: OrchestratorSettings | None = None, *, container: OrchestratorContainer | None = None
) -> FastAPI:
    """Create M3. Pass a prebuilt container to replace adapters (tests)."""
    settings = settings or OrchestratorSettings()  # type: ignore[call-arg]
    container = container or build_orchestrator_container(settings)
    app = create_service(
        "orchestrator",
        settings,
        readiness=container.ready,
        on_startup=container.start,
        on_shutdown=container.stop,
    )

    @app.exception_handler(DomainError)
    async def handle_domain_error(_: Request, exc: DomainError) -> JSONResponse:
        return error_response(exc.status, exc.code)

    guard = require_internal_token(settings.internal_token.get_secret_value())
    router = APIRouter(
        prefix="/internal",
        dependencies=[Depends(guard)],
        responses={401: {"model": ErrorEnvelope}, 422: {"model": ErrorEnvelope}},
    )

    @router.post("/runs/{run_id}/execute", status_code=202, response_model=ExecuteAccepted)
    def execute(run_id: Identifier) -> ExecuteAccepted:
        """Queue a stored run for execution. Repeated requests are harmless."""
        container.dispatcher.submit(run_id)
        return ExecuteAccepted(run_id=run_id, accepted=True)

    @router.post("/what-if", response_model=WhatIfResult)
    async def what_if(current: Verdict) -> WhatIfResult:
        if not isinstance(container.store, HttpRunStore) or container.verdicts is None:
            raise ApiError(503, "what_if_unavailable")
        context = await asyncio.to_thread(
            container.store.evaluation, current.run_id, current.idea_id
        )
        baseline = context.baseline
        if baseline.version != current.version:
            raise ApiError(404, "not_found")
        # Stored verdict scores already include any accepted objection adjustments.
        request = baseline.model_copy(update={"scores": current.scores})
        try:
            result = await container.verdicts.what_if(request)
        except TransientError as exc:
            raise ApiError(503, "what_if_unavailable") from exc
        return result.model_copy(update={"current": current})

    app.include_router(router)
    return app
