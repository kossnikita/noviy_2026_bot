from __future__ import annotations

import hashlib

from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import inspect, select, text

from core.bootstrap import bootstrap
from core.db import create_db
from core.models import ApiToken, Photo, Setting


def _alembic_cfg() -> AlembicConfig:
    root = __import__("pathlib").Path(__file__).resolve().parents[2]
    cfg = AlembicConfig(str(root / "api" / "alembic.ini"))
    cfg.set_main_option("prepend_sys_path", str(root))
    cfg.set_main_option("script_location", str(root / "api" / "alembic"))
    return cfg


def test_migration_deduplicates_photo_names_and_upgrades(tmp_path, monkeypatch):
    db_path = tmp_path / "mig.sqlite3"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setenv("DATABASE_URL", "")

    cfg = _alembic_cfg()
    command.upgrade(cfg, "20261220_0001")

    db = create_db(database_url="", db_path=str(db_path))
    try:
        with db.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO photos (name, url, added_by) VALUES "
                    "('dup.jpg', '/img/dup.jpg', 1),"
                    "('dup.jpg', '/img/dup.jpg', 2),"
                    "('other.jpg', '/img/other.jpg', 3)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO voucher_messages "
                    "(user_id, voucher_code, message_id) VALUES (1, '1234', 99)"
                )
            )

        command.upgrade(cfg, "head")

        insp = inspect(db.engine)
        assert "delivery_jobs" in insp.get_table_names()
        assert "app_locks" in insp.get_table_names()
        cols = {c["name"] for c in insp.get_columns("voucher_messages")}
        assert "cleanup_claimed_at" in cols
        assert "cleanup_lease_until" in cols
        with db.session() as s:
            names = list(s.scalars(select(Photo.name).order_by(Photo.name)))
            assert names == ["dup.jpg", "other.jpg"]
    finally:
        db.engine.dispose()


def test_migration_lock_file_is_created_on_sqlite(tmp_path, monkeypatch):
    db_path = tmp_path / "miglock.sqlite3"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setenv("DATABASE_URL", "")
    cfg = _alembic_cfg()
    command.upgrade(cfg, "head")
    assert (tmp_path / "miglock.sqlite3.migrate.lock").exists()


def test_bootstrap_is_idempotent_and_env_token_created_once(
    tmp_path, monkeypatch
):
    db_path = tmp_path / "boot.sqlite3"
    db = create_db(database_url="", db_path=str(db_path))
    try:
        from api.db_sa import Base

        Base.metadata.create_all(db.engine)
        monkeypatch.setenv("BOT_API_TOKEN", "env-secret")
        first = bootstrap(db)
        assert first.settings_created > 0
        assert first.token_created is True

        second = bootstrap(db)
        assert second.settings_created == 0
        assert second.token_created is False

        with db.session() as s:
            assert s.scalar(select(Setting.key)) is not None
            token_hash = hashlib.sha256(
                b"env-secret"
            ).hexdigest()
            rows = list(
                s.scalars(
                    select(ApiToken).where(ApiToken.token_hash == token_hash)
                )
            )
            assert len(rows) == 1
    finally:
        db.engine.dispose()
