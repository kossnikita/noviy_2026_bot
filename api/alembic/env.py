from __future__ import annotations

import logging
import os
from contextlib import contextmanager
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import engine_from_config, pool, text
from sqlalchemy.engine import make_url

from core.db import build_database_url
from core.models import Base


config = context.config

if config.config_file_name is not None:
    if not logging.getLogger().handlers:
        fileConfig(config.config_file_name, disable_existing_loggers=False)


target_metadata = Base.metadata

# Arbitrary but stable 64-bit key for PostgreSQL advisory lock during migrations.
_POSTGRES_MIGRATION_LOCK_KEY = 0x6E6F7669792026


def _get_url() -> str:
    database_url = os.getenv("DATABASE_URL", "").strip()
    db_path = os.getenv("DB_PATH", "database.sqlite3").strip()
    return build_database_url(database_url, db_path)


@contextmanager
def _sqlite_file_lock(url: str):
    parsed = make_url(url)
    database = parsed.database or ""
    if not database or database == ":memory:" or "mode=memory" in database:
        yield
        return
    try:
        import fcntl

        lock_path = Path(database).resolve()
        lock_path = lock_path.with_name(lock_path.name + ".migrate.lock")
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with open(lock_path, "w") as lock_file:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
    except ImportError:  # pragma: no cover - non-POSIX
        yield


def run_migrations_offline() -> None:
    url = _get_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    url = _get_url()
    section = config.get_section(config.config_ini_section, {})
    section["sqlalchemy.url"] = url

    connectable = engine_from_config(
        section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with _sqlite_file_lock(url):
        with connectable.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                compare_type=True,
            )

            with context.begin_transaction():
                if connection.dialect.name == "postgresql":
                    connection.execute(
                        text("SELECT pg_advisory_xact_lock(:key)"),
                        {"key": _POSTGRES_MIGRATION_LOCK_KEY},
                    )
                context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
