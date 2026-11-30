"""Composition root for the gateway: clients for M2 and M3 only."""

import asyncio
from dataclasses import dataclass, field

import httpx2

from services.gateway.profile_client import OrchestratorClient, ProfileClient
from services.gateway.settings import GatewaySettings
from shared.internal import HEADER
from shared.internal_client import InternalClient


@dataclass
class Container:
    settings: GatewaySettings
    profile: ProfileClient
    orchestrator: OrchestratorClient
    _closers: list[httpx2.Client] = field(default_factory=list)

    async def stop(self) -> None:
        for client in self._closers:
            client.close()

    async def ready(self) -> bool:
        """Ready only when both internal services report ready."""
        results = await asyncio.gather(
            asyncio.to_thread(self.profile.ready), asyncio.to_thread(self.orchestrator.ready)
        )
        return all(results)


def build_container(
    settings: GatewaySettings,
    *,
    profile_http: httpx2.Client | None = None,
    orchestrator_http: httpx2.Client | None = None,
) -> Container:
    """Create clients. Passing HTTP clients lets tests route calls to in-process apps."""
    if settings.profile_url is None or settings.orchestrator_url is None:
        raise ValueError("profile_url and orchestrator_url are required")
    assert settings.internal_token is not None
    token = settings.internal_token.get_secret_value()
    closers: list[httpx2.Client] = []

    def make(url: str, supplied: httpx2.Client | None) -> InternalClient:
        client = supplied or httpx2.Client(
            base_url=url, timeout=settings.upstream_timeout_seconds, headers={HEADER: token}
        )
        if supplied is None:
            closers.append(client)
        return InternalClient(client, token)

    return Container(
        settings=settings,
        profile=ProfileClient(make(settings.profile_url, profile_http)),
        orchestrator=OrchestratorClient(make(settings.orchestrator_url, orchestrator_http)),
        _closers=closers,
    )
