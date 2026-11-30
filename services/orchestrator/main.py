"""M3 FastAPI entry point: internal run execution API."""

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.responses import JSONResponse

from services.orchestrator.container import OrchestratorContainer, build_orchestrator_container
from services.orchestrator.settings import OrchestratorSettings
from shared.errors import DomainError
from shared.http import ErrorEnvelope, create_service, error_response
from shared.internal import require_internal_token
from shared.schemas.common import Identifier
from shared.schemas.internal import ExecuteAccepted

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

    app.include_router(router)
    return app
