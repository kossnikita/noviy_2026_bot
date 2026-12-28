from __future__ import annotations

from pathlib import Path

import pytest

from core.db import Db, create_db

from core.models import Base


def make_file_db(tmp_path: Path) -> Db:
    db_path = tmp_path / "concurrency.sqlite3"
    db = create_db(
        database_url=f"sqlite:///{db_path}",
        db_path=str(db_path),
    )
    Base.metadata.create_all(db.engine)
    return db


@pytest.fixture()
def file_db(tmp_path):
    db = make_file_db(tmp_path)
    try:
        yield db
    finally:
        try:
            db.engine.dispose()
        except Exception:
            pass
