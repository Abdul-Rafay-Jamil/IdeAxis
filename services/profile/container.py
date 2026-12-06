"""Composition root for the M2 service."""

import asyncio
from dataclasses import dataclass

from sqlalchemy import Engine, select

from services.profile.cache import Cache, InMemoryCache, ObservableCache, RateLimiter, RedisCache
from services.profile.db import create_db_engine, create_session_factory
from services.profile.models import (
    ReplayRow,
    RevokedTokenRow,
    RunControlRow,
    RunRow,
    UserRow,
    VerdictRow,
)
from services.profile.repositories import (
    SqlIdeaRepository,
    SqlProfileRepository,
    SqlRunRepository,
    SqlTokenRevocations,
    SqlUserRepository,
)
from services.profile.security import PasswordHasher, TokenService
from services.profile.service import AccountService, ProfileService, ReadService, ValidationService
from services.profile.settings import ProfileSettings


@dataclass
class ProfileContainer:
    settings: ProfileSettings
    engine: Engine
    accounts: AccountService
    profiles: ProfileService
    drafts: SqlProfileRepository
    validation: ValidationService
    reads: ReadService
    runs: SqlRunRepository
    ideas: SqlIdeaRepository
    cache: ObservableCache
    limiter: RateLimiter

    async def stop(self) -> None:
        self.engine.dispose()

    async def ready(self) -> bool:
        """Require the migrated run schema. Redis is optional for readiness."""

        def probe() -> bool:
            with self.engine.connect() as connection:
                connection.execute(select(RunRow.request_fingerprint).limit(0))
                connection.execute(select(ReplayRow.run_id).limit(0))
                connection.execute(select(RunControlRow.run_id).limit(0))
                connection.execute(
                    select(RunRow.challenge_request, RunRow.challenge_result).limit(0)
                )
                connection.execute(select(VerdictRow.evaluation).limit(0))
                connection.execute(select(UserRow.onboarding_draft).limit(0))
                connection.execute(select(RevokedTokenRow.digest).limit(0))
            return True

        try:
            return await asyncio.to_thread(probe)
        except Exception:
            return False


def build_profile_container(
    settings: ProfileSettings, *, engine: Engine | None = None, cache: Cache | None = None
) -> ProfileContainer:
    engine = engine or create_db_engine(settings.database_url.get_secret_value())
    sessions = create_session_factory(engine)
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
    hasher = PasswordHasher(
        time_cost=settings.password_time_cost, memory_cost_kib=settings.password_memory_kib
    )
    tokens = TokenService(settings.auth_secret.get_secret_value(), settings.token_ttl_seconds)
    return ProfileContainer(
        settings=settings,
        engine=engine,
        accounts=AccountService(
            SqlUserRepository(sessions), hasher, tokens, revocations=SqlTokenRevocations(sessions)
        ),
        profiles=ProfileService(profiles),
        drafts=profiles,
        validation=ValidationService(
            profiles, ideas, runs, settings.evidence_mode, scoring_mode=settings.scoring_mode
        ),
        reads=ReadService(ideas, runs, scoring_mode=settings.scoring_mode),
        runs=runs,
        ideas=ideas,
        cache=observable,
        limiter=RateLimiter(observable),
    )
