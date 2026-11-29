"""M1 FastAPI entry point."""

from fastapi import FastAPI
from pydantic_settings import SettingsConfigDict

from shared.http import ServiceSettings, create_service


class GatewaySettings(ServiceSettings):
    model_config = SettingsConfigDict(env_prefix="IDEAXIS_GATEWAY_")


def create_app(settings: GatewaySettings | None = None) -> FastAPI:
    return create_service("gateway", settings or GatewaySettings())
