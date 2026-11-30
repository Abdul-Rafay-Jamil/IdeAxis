"""Alembic environment. The URL comes from the environment and is never written to a file."""

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import Connection

from services.profile import models  # noqa: F401  (registers the tables)
from services.profile.db import Base, create_db_engine

config = context.config
if config.config_file_name is not None and config.attributes.get("connection") is None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _run(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations() -> None:
    connection = config.attributes.get("connection")
    if connection is not None:
        _run(connection)
        return
    url = os.environ.get("IDEAXIS_GATEWAY_DATABASE_URL")
    if not url:
        raise SystemExit("Set IDEAXIS_GATEWAY_DATABASE_URL to run migrations.")
    engine = create_db_engine(url)
    with engine.connect() as connection:
        _run(connection)
        connection.commit()
    engine.dispose()


run_migrations()
