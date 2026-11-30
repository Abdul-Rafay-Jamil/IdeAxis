"""Composition root for the gateway process (M1 hosting the M2 and M3 libraries)."""

import asyncio
from dataclasses import dataclass

import httpx2
from sqlalchemy import Engine, text

from services.gateway.settings import GatewaySettings
from services.orchestrator.dispatch import AsyncioDispatcher, RunDispatcher
from services.orchestrator.fixtures import FixtureEvidenceProvider, fixture_agents
from services.orchestrator.ports import EvidenceProvider, ValidationAgent, VerdictClient
from services.orchestrator.retry import RetryPolicy
from services.orchestrator.verdict_client import HttpVerdictClient
from services.orchestrator.workflow import ValidateWorkflow, WorkflowConfig
from services.profile.cache import Cache, InMemoryCache, ObservableCache, RateLimiter, RedisCache
from services.profile.db import create_db_engine, create_session_factory
from services.profile.repositories import (
    SqlIdeaRepository,
    SqlProfileRepository,
    SqlRunRepository,
    SqlUserRepository,
)
from services.profile.security import PasswordHasher, TokenService
from services.profile.service import AccountService, ProfileService, ReadService, ValidationService


@dataclass
class Container:
    settings: GatewaySettings
    engine: Engine
    accounts: AccountService
    profiles: ProfileService
    validation: ValidationService
    reads: ReadService
    cache: ObservableCache
    limiter: RateLimiter
    workflow: ValidateWorkflow
    dispatcher: RunDispatcher
    http_client: httpx2.AsyncClient | None = None

    async def start(self) -> None:
        if isinstance(self.dispatcher, AsyncioDispatcher):
            await self.dispatcher.start()

    async def stop(self) -> None:
        if isinstance(self.dispatcher, AsyncioDispatcher):
            await self.dispatcher.stop()
        if self.http_client is not None:
            await self.http_client.aclose()
        self.engine.dispose()

    async def ready(self) -> bool:
        def probe() -> bool:
            with self.engine.connect() as connection:
                connection.execute(text("SELECT 1"))
            return True

        try:
            return await asyncio.to_thread(probe)
        except Exception:
            return False


def build_container(
    settings: GatewaySettings,
    *,
    engine: Engine | None = None,
    cache: Cache | None = None,
    verdict_client: VerdictClient | None = None,
    evidence: EvidenceProvider | None = None,
    agents: list[ValidationAgent] | None = None,
) -> Container:
    """Wire production adapters. Arguments replace one adapter each, mainly for tests."""
    if settings.database_url is None or settings.auth_secret is None:
        raise ValueError("database_url and auth_secret are required to build the application")
    engine = engine or create_db_engine(settings.database_url.get_secret_value())
    sessions = create_session_factory(engine)
    users = SqlUserRepository(sessions)
    profiles = SqlProfileRepository(sessions)
    ideas = SqlIdeaRepository(sessions)
    runs = SqlRunRepository(sessions)

    if cache is None:
        cache = (
            RedisCache.from_url(settings.redis_url.get_secret_value())
            if settings.redis_url is not None
            else InMemoryCache()
        )
    observable = ObservableCache(cache)

    http_client: httpx2.AsyncClient | None = None
    if verdict_client is None:
        http_client = httpx2.AsyncClient(
            base_url=settings.verdict_url, timeout=settings.verdict_timeout_seconds
        )
        verdict_client = HttpVerdictClient(http_client)
    provider: EvidenceProvider = evidence or FixtureEvidenceProvider(settings.mock_default_scenario)
    agents = agents or list(fixture_agents(settings.mock_default_scenario))

    workflow = ValidateWorkflow(
        runs,
        ideas,
        provider,
        agents,
        verdict_client,
        observable,
        WorkflowConfig(
            rubrics_version=settings.rubrics_version,
            retry=RetryPolicy(
                attempts=settings.retry_attempts,
                timeout_seconds=settings.scorer_timeout_seconds,
                backoff_seconds=settings.retry_backoff_seconds,
            ),
            cache_ttl_seconds=settings.cache_ttl_seconds,
        ),
    )
    hasher = PasswordHasher(
        time_cost=settings.password_time_cost, memory_cost_kib=settings.password_memory_kib
    )
    tokens = TokenService(settings.auth_secret.get_secret_value(), settings.token_ttl_seconds)
    return Container(
        settings=settings,
        engine=engine,
        accounts=AccountService(users, hasher, tokens),
        profiles=ProfileService(profiles),
        validation=ValidationService(profiles, ideas, runs, provider.mode),
        reads=ReadService(ideas, runs),
        cache=observable,
        limiter=RateLimiter(observable),
        workflow=workflow,
        dispatcher=AsyncioDispatcher(workflow, settings.max_concurrent_runs),
        http_client=http_client,
    )
