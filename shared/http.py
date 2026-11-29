"""HTTP application setup shared by the two independently deployed services."""

import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from time import perf_counter
from typing import Literal

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic_settings import BaseSettings
from starlette.exceptions import HTTPException

from shared.schemas.common import Contract


class ServiceSettings(BaseSettings):
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"


class ErrorDetail(Contract):
    code: str


class ErrorEnvelope(Contract):
    error: ErrorDetail


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        data = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "event": record.getMessage(),
        }
        data.update(getattr(record, "fields", {}))
        return json.dumps(data, separators=(",", ":"))


def create_service(name: str, settings: ServiceSettings) -> FastAPI:
    logger = logging.getLogger(f"ideaxis.{name}")

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonFormatter())
        logger.setLevel(settings.log_level)
        logger.propagate = False
        logger.addHandler(handler)
        logger.info("service_started", extra={"fields": {"service": name}})
        try:
            yield
        finally:
            logger.removeHandler(handler)
            handler.close()

    app = FastAPI(
        title=f"IdeAxis {name}",
        version="1.0.0",
        lifespan=lifespan,
        responses={500: {"model": ErrorEnvelope}},
    )

    @app.middleware("http")
    async def log_request(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        started = perf_counter()
        try:
            response = await call_next(request)
        except Exception as exc:
            logger.error(
                "unexpected_error",
                extra={"fields": {"service": name, "exception_type": type(exc).__name__}},
            )
            response = error_response(500, "internal_error")
        logger.info(
            "request_completed",
            extra={
                "fields": {
                    "service": name,
                    "method": request.method,
                    "status": response.status_code,
                    "latency_ms": round((perf_counter() - started) * 1000, 2),
                }
            },
        )
        return response

    @app.exception_handler(HTTPException)
    async def handle_http_error(_: Request, exc: HTTPException) -> JSONResponse:
        code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "http_error")
        return error_response(exc.status_code, code, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_: Request, __: RequestValidationError) -> JSONResponse:
        return error_response(422, "invalid_request")

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": name}

    @app.get("/ready")
    async def ready() -> dict[str, str]:
        return {"status": "ready", "service": name}

    return app


def error_response(
    status: int, code: str, *, headers: Mapping[str, str] | None = None
) -> JSONResponse:
    body = ErrorEnvelope(error=ErrorDetail(code=code))
    return JSONResponse(body.model_dump(), status_code=status, headers=headers)
