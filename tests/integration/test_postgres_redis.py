"""Infrastructure integration tests against real PostgreSQL and Redis.

Skipped locally unless both URLs are provided. CI sets IDEAXIS_REQUIRE_INTEGRATION=1 so a
missing service fails the job instead of skipping silently.

    IDEAXIS_TEST_DATABASE_URL=postgresql+psycopg://user:pass@localhost:5432/ideaxis_test
    IDEAXIS_TEST_REDIS_URL=redis://localhost:6379/15
"""

import os
import threading
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
import redis
from alembic import command
from alembic.config import Config
from sqlalchemy import text

from services.profile.cache import RedisCache
from services.profile.db import Base, create_db_engine, create_session_factory
from services.profile.repositories import (
    DuplicateEmail,
    SqlIdeaRepository,
    SqlRunRepository,
    SqlUserRepository,
)
from tests.conftest import Harness

DATABASE_URL = os.environ.get("IDEAXIS_TEST_DATABASE_URL")
REDIS_URL = os.environ.get("IDEAXIS_TEST_REDIS_URL")
REQUIRED = os.environ.get("IDEAXIS_REQUIRE_INTEGRATION") == "1"
ROOT = Path(__file__).resolve().parents[2]

if not (DATABASE_URL and REDIS_URL):
    if REQUIRED:
        raise RuntimeError("integration services are required but not configured")
    pytest.skip("PostgreSQL and Redis URLs are not configured", allow_module_level=True)


@pytest.fixture
def pg_url() -> Iterator[str]:
    """A freshly migrated schema, created through Alembic exactly as in deployment."""
    assert DATABASE_URL is not None
    engine = create_db_engine(DATABASE_URL)
    with engine.begin() as connection:
        Base.metadata.drop_all(connection)
        connection.execute(text("DROP TABLE IF EXISTS alembic_version"))
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    engine.dispose()
    yield DATABASE_URL


def test_postgres_repositories(pg_url: str) -> None:
    engine = create_db_engine(pg_url)
    sessions = create_session_factory(engine)
    users = SqlUserRepository(sessions)
    user = users.create("u_pg", "pg@example.com", "hash")
    with pytest.raises(DuplicateEmail):
        users.create("u_pg2", "pg@example.com", "hash")
    ideas = SqlIdeaRepository(sessions)
    ideas.create(user.id, "idea_pg", "Title", "seed")
    versions: list[int] = []

    def add(n: int) -> None:
        added = ideas.add_version(user.id, "idea_pg", f"text {n}")
        assert added is not None
        versions.append(added.version)

    threads = [threading.Thread(target=add, args=(n,)) for n in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(versions) == list(range(2, 10))
    assert SqlRunRepository(sessions).get("missing") is None
    engine.dispose()


def test_redis_cache_round_trip_and_counter() -> None:
    assert REDIS_URL is not None
    cache = RedisCache.from_url(REDIS_URL)
    key = f"ideaxis:test:{uuid.uuid4().hex}"
    assert cache.ping()
    assert cache.get(key) is None
    cache.set(key, "value", 30)
    assert cache.get(key) == "value"
    counter = f"{key}:count"
    assert [cache.incr(counter, 30) for _ in range(3)] == [1, 2, 3]
    client = redis.Redis.from_url(REDIS_URL)
    assert 0 < client.ttl(key) <= 30
    client.delete(key, counter)


def test_validate_end_to_end_on_postgres_and_redis(
    pg_url: str, make_harness: Callable[..., Harness]
) -> None:
    harness = make_harness(database_url=pg_url, redis_url=REDIS_URL)
    headers = harness.with_profile(f"{uuid.uuid4().hex}@example.com")
    first = harness.submit(headers, f"PostgreSQL idea {uuid.uuid4().hex}")
    run = harness.wait(headers, first["run_id"], timeout=30)
    assert run["status"] == "succeeded" and run["verdict"]["verdict"] == "GO"
    second = harness.submit(headers, "PostgreSQL idea again", idea_id=first["idea_id"])
    harness.wait(headers, second["run_id"], timeout=30)
    third = harness.submit(headers, "PostgreSQL idea again", idea_id=first["idea_id"])
    harness.wait(headers, third["run_id"], timeout=30)
    assert harness.container.cache.stats.hits == 1  # third run reused the second run's inputs
    versions = harness.client.get(f"/ideas/{first['idea_id']}/versions", headers=headers).json()
    assert [v["version"]["version"] for v in versions["versions"]] == [1, 2]
