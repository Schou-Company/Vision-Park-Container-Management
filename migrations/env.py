"""Alembic environment: uses the app's engine, so the Postgres search_path (DB_SCHEMA) applies and every
table, view and the alembic_version table live in our own schema."""
import logging
from logging.config import fileConfig

from alembic import context
from sqlalchemy import text

from app.config import get_settings
from app.db import Base, engine
from app import models  # noqa: F401 - register tables

config = context.config
if config.config_file_name:
    fileConfig(config.config_file_name)
log = logging.getLogger("alembic.env")
settings = get_settings()


def run_migrations_online() -> None:
    schema = settings.db_schema if settings.is_postgres else None
    with engine.connect() as conn:
        if schema:
            exists = conn.execute(text("SELECT 1 FROM pg_namespace WHERE nspname = :s"), {"s": schema}).scalar()
            if not exists:
                log.info("creating schema %s", schema)
                conn.execute(text(f'CREATE SCHEMA "{schema}"'))
                conn.commit()
        context.configure(connection=conn, target_metadata=Base.metadata, version_table_schema=schema,
                          include_schemas=False)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    raise SystemExit("Offline mode is not supported; run against the database.")
run_migrations_online()
