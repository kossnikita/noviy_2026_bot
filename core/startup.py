"""Database startup helpers shared by the full runtime and standalone apps."""

from __future__ import annotations

import logging

from core.bootstrap import bootstrap
from core.db import Db, build_database_url, create_db
from core.env import get_env
from core.migrations import upgrade_head

logger = logging.getLogger("startup")


def init_database(
    *,
    database_url: str | None = None,
    db_path: str | None = None,
    migrate: bool = True,
    run_bootstrap: bool = True,
) -> Db:
    database_url = (
        database_url
        if database_url is not None
        else (get_env("DATABASE_URL") or "")
    )
    db_path = (
        db_path
        if db_path is not None
        else (get_env("DB_PATH", "database.sqlite3") or "database.sqlite3")
    )
    target = build_database_url(database_url, db_path)
    try:
        db = create_db(database_url=database_url, db_path=db_path)
    except Exception as exc:
        raise RuntimeError(f"Invalid database configuration ({target}): {exc}") from exc
    if migrate:
        upgrade_head()
    if run_bootstrap:
        bootstrap(db)
    return db
