"""M1 FastAPI entry point."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from services.gateway.container import Container, build_container
from services.gateway.routes import build_router
from services.gateway.settings import GatewaySettings
from services.profile.errors import DomainError
from shared.http import create_service, error_response

__all__ = ["GatewaySettings", "create_app"]


def create_app(
    settings: GatewaySettings | None = None, *, container: Container | None = None
) -> FastAPI:
    """Create the gateway. Pass a prebuilt container to replace adapters (tests)."""
    settings = settings or GatewaySettings()
    if container is None and settings.database_url is not None:
        container = build_container(settings)
    if container is None:
        return create_service("gateway", settings)

    app = create_service(
        "gateway",
        settings,
        readiness=container.ready,
        on_startup=container.start,
        on_shutdown=container.stop,
    )

    @app.exception_handler(DomainError)
    async def handle_domain_error(_: Request, exc: DomainError) -> JSONResponse:
        headers = {"WWW-Authenticate": "Bearer"} if exc.status == 401 else None
        return error_response(exc.status, exc.code, headers=headers)

    app.include_router(build_router(container))
    return app
