"""Alembic environment for the M6 knowledge base (schema ``kb``).

Kept separate from M2's ``migrations/`` so each module owns its tables and version history:
M2 tracks ``public.alembic_version``; M6 tracks ``kb.alembic_version``. PostgreSQL only, because
the schema uses pgvector and generated tsvector columns.

    IDEAXIS_KB_DATABASE_URL=postgresql+psycopg://... alembic -c alembic_kb.ini upgrade head
"""

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import Connection, create_engine, text

config = context.config
if config.config_file_name is not None and config.attributes.get("connection") is None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)


def _run(connection: Connection) -> None:
    connection.execute(text("CREATE SCHEMA IF NOT EXISTS kb"))
    context.configure(
        connection=connection,
        target_metadata=None,
        version_table="alembic_version",
        version_table_schema="kb",
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations() -> None:
    connection = config.attributes.get("connection")
    if connection is not None:
        _run(connection)
        return
    url = os.environ.get("IDEAXIS_KB_DATABASE_URL")
    if not url:
        raise SystemExit("Set IDEAXIS_KB_DATABASE_URL to run knowledge-base migrations.")
    engine = create_engine(url)
    with engine.connect() as connection:
        _run(connection)
        connection.commit()
    engine.dispose()


run_migrations()
