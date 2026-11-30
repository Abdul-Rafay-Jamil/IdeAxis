"""M2 FastAPI entry point: internal profile, session, persistence and cache API."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from services.profile.container import ProfileContainer, build_profile_container
from services.profile.routes import build_router
from services.profile.settings import ProfileSettings
from shared.errors import DomainError
from shared.http import create_service, error_response

__all__ = ["ProfileSettings", "create_app"]


def create_app(
    settings: ProfileSettings | None = None, *, container: ProfileContainer | None = None
) -> FastAPI:
    """Create M2. Pass a prebuilt container to replace adapters (tests)."""
    settings = settings or ProfileSettings()  # type: ignore[call-arg]
    container = container or build_profile_container(settings)
    app = create_service("profile", settings, readiness=container.ready, on_shutdown=container.stop)

    @app.exception_handler(DomainError)
    async def handle_domain_error(_: Request, exc: DomainError) -> JSONResponse:
        return error_response(exc.status, exc.code)

    app.include_router(build_router(container))
    return app
