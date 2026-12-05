"""The Alembic revision must create exactly the schema the ORM models declare."""

from pathlib import Path

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import inspect

from services.profile.container import build_profile_container
from services.profile.db import Base, create_db_engine
from services.profile.main import create_app
from services.profile.settings import ProfileSettings

ROOT = Path(__file__).resolve().parents[1]


def config() -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    return cfg


def test_migration_matches_models_and_is_reversible(tmp_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{tmp_path / 'migrated.sqlite'}")
    cfg = config()
    with engine.begin() as connection:
        cfg.attributes["connection"] = connection
        command.upgrade(cfg, "head")
    with engine.connect() as connection:
        diff = compare_metadata(MigrationContext.configure(connection), Base.metadata)
        assert diff == []
        assert "alembic_version" in inspect(connection).get_table_names()
    with engine.begin() as connection:
        cfg.attributes["connection"] = connection
        command.downgrade(cfg, "base")
    assert set(inspect(engine).get_table_names()) == {"alembic_version"}


def test_there_is_a_single_linear_history() -> None:
    script = ScriptDirectory.from_config(config())
    assert script.get_heads() == ["0003"]


def test_profile_is_not_ready_until_run_schema_is_migrated(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'readiness.sqlite'}"
    settings = ProfileSettings(
        database_url=SecretStr(url),
        auth_secret=SecretStr("a" * 32),
        internal_token=SecretStr("b" * 32),
    )
    container = build_profile_container(settings)
    cfg = config()
    with TestClient(create_app(settings, container=container)) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/ready").status_code == 503
        with container.engine.begin() as connection:
            cfg.attributes["connection"] = connection
            command.upgrade(cfg, "0001")
        assert client.get("/ready").status_code == 503
        with container.engine.begin() as connection:
            cfg.attributes["connection"] = connection
            command.upgrade(cfg, "head")
        assert client.get("/ready").status_code == 200
