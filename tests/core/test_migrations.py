from __future__ import annotations

import hashlib

from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError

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


def test_migration_0003_adds_media_columns_and_unique_index(
    tmp_path, monkeypatch
):
    db_path = tmp_path / "media_mig.sqlite3"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setenv("DATABASE_URL", "")

    cfg = _alembic_cfg()
    command.upgrade(cfg, "20261220_0002")

    db = create_db(database_url="", db_path=str(db_path))
    try:
        with db.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO photos (name, url, added_by) VALUES "
                    "('old.jpg', '/img/old.jpg', 5)"
                )
            )

        command.upgrade(cfg, "head")

        insp = inspect(db.engine)
        columns = {c["name"] for c in insp.get_columns("photos")}
        for name in (
            "file_unique_id",
            "media_type",
            "mime_type",
            "width",
            "height",
            "duration",
            "source_duration",
            "fps",
            "file_size",
            "sha256",
            "media_group_id",
            "chat_id",
            "message_id",
            "caption",
            "message_date",
        ):
            assert name in columns

        indexes = {
            idx["name"]: idx
            for idx in insp.get_indexes("photos")
        }
        assert "uq_photos_file_unique_id" in indexes
        assert indexes["uq_photos_file_unique_id"]["unique"]

        with db.session() as s:
            old = s.scalar(select(Photo).where(Photo.name == "old.jpg"))
            assert old is not None
            assert old.media_type == "photo"
            assert old.file_unique_id is None

        with db.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO photos "
                    "(name, url, added_by, media_type, file_unique_id) VALUES "
                    "('a.jpg', '/img/a.jpg', 1, 'photo', NULL),"
                    "('b.jpg', '/img/b.jpg', 2, 'photo', NULL),"
                    "('c.jpg', '/img/c.jpg', 3, 'photo', 'dupe-1'),"
                    "('d.jpg', '/img/d.jpg', 4, 'photo', 'dupe-2')"
                )
            )
        try:
            with db.engine.begin() as conn:
                conn.execute(
                    text(
                        "INSERT INTO photos "
                        "(name, url, added_by, media_type, file_unique_id) "
                        "VALUES ('e.jpg', '/img/e.jpg', 5, 'photo', 'dupe-1')"
                    )
                )
            raise AssertionError("unique index did not reject duplicate")
        except IntegrityError:
            pass

        with db.session() as s:
            assert len(list(s.scalars(select(Photo)))) == 5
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


def test_migration_0004_adds_td_tables_and_media_fields(
    tmp_path, monkeypatch
):
    db_path = tmp_path / "td_mig.sqlite3"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setenv("DATABASE_URL", "")

    cfg = _alembic_cfg()
    command.upgrade(cfg, "20261220_0003")

    db = create_db(database_url="", db_path=str(db_path))
    try:
        with db.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO photos (name, url, added_by, media_type) "
                    "VALUES ('old.jpg', '/media/old.jpg', 5, 'photo')"
                )
            )

        command.upgrade(cfg, "head")

        insp = inspect(db.engine)
        assert "td_events" in insp.get_table_names()
        assert "td_screen_state" in insp.get_table_names()
        columns = {c["name"] for c in insp.get_columns("photos")}
        for name in (
            "public_id",
            "tags_json",
            "person",
            "removed_at",
            "removed_reason",
        ):
            assert name in columns
        indexes = {idx["name"]: idx for idx in insp.get_indexes("photos")}
        assert bool(indexes["uq_photos_public_id"]["unique"]) is True

        with db.session() as s:
            state = s.execute(
                text("SELECT blackout, paused, phase, chat_media, pads FROM td_screen_state WHERE id=1")
            ).one()
            assert tuple(state) == (0, 0, "auto", 1, 1)
            assert s.execute(text("SELECT COUNT(*) FROM td_events")).scalar() == 0

        with db.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO photos "
                    "(name, url, added_by, media_type, public_id) VALUES "
                    "('a.jpg', '/media/a.jpg', 1, 'photo', 'm_a'),"
                    "('b.jpg', '/media/b.jpg', 2, 'photo', 'm_b')"
                )
            )
        try:
            with db.engine.begin() as conn:
                conn.execute(
                    text(
                        "INSERT INTO photos "
                        "(name, url, added_by, media_type, public_id) VALUES "
                        "('c.jpg', '/media/c.jpg', 3, 'photo', 'm_a')"
                    )
                )
            raise AssertionError("public_id unique index did not work")
        except IntegrityError:
            pass

        command.downgrade(cfg, "20261220_0003")
        insp = inspect(db.engine)
        assert "td_events" not in insp.get_table_names()
        assert "td_screen_state" not in insp.get_table_names()
        columns = {c["name"] for c in insp.get_columns("photos")}
        assert "public_id" not in columns

        command.upgrade(cfg, "head")
    finally:
        db.engine.dispose()


def test_migration_0005_adds_guest_payments_tables(tmp_path, monkeypatch):
    db_path = tmp_path / "guest_mig.sqlite3"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setenv("DATABASE_URL", "")

    cfg = _alembic_cfg()
    command.upgrade(cfg, "20261220_0004")

    db = create_db(database_url="", db_path=str(db_path))
    try:
        command.upgrade(cfg, "head")
        insp = inspect(db.engine)
        assert "guest_payments" in insp.get_table_names()
        assert "guest_payment_ui_messages" in insp.get_table_names()
        payment_cols = {
            c["name"]: c for c in insp.get_columns("guest_payments")
        }
        for name in (
            "id",
            "user_id",
            "second_user_id",
            "amount_minor",
            "currency",
            "guests_covered",
            "source",
            "payer_details",
            "created_by",
            "created_at",
            "cancelled_at",
            "cancelled_by",
        ):
            assert name in payment_cols
        assert payment_cols["second_user_id"]["nullable"] is True
        ui_cols = {
            c["name"]: c
            for c in insp.get_columns("guest_payment_ui_messages")
        }
        for name in (
            "id",
            "admin_id",
            "chat_id",
            "message_id",
            "kind",
            "attempts",
            "last_error",
            "created_at",
        ):
            assert name in ui_cols
        payment_indexes = {
            idx["name"]: idx for idx in insp.get_indexes("guest_payments")
        }
        assert payment_indexes["uq_guest_payments_active_user"]["unique"]
        assert payment_indexes["uq_guest_payments_active_second_user"][
            "unique"
        ]
        ui_indexes = {
            idx["name"]: idx
            for idx in insp.get_indexes("guest_payment_ui_messages")
        }
        assert ui_indexes["uq_guest_payment_ui_messages_chat_message"][
            "unique"
        ]

        # Partial uniqueness: only active rows conflict.
        with db.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO guest_payments "
                    "(user_id, amount_minor, currency, guests_covered, source, "
                    "created_at) VALUES (1, 500000, 'KZT', 1, 'manual', "
                    "CURRENT_TIMESTAMP)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO guest_payments "
                    "(user_id, amount_minor, currency, guests_covered, source, "
                    "created_at, cancelled_at) VALUES (1, 500000, 'KZT', 1, "
                    "'manual', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                )
            )
        try:
            with db.engine.begin() as conn:
                conn.execute(
                    text(
                        "INSERT INTO guest_payments "
                        "(user_id, amount_minor, currency, guests_covered, "
                        "source, created_at) VALUES "
                        "(1, 500000, 'KZT', 1, 'manual', CURRENT_TIMESTAMP)"
                    )
                )
            raise AssertionError("active partial unique index did not work")
        except IntegrityError:
            pass

        command.downgrade(cfg, "20261220_0004")
        insp = inspect(db.engine)
        assert "guest_payments" not in insp.get_table_names()
        assert "guest_payment_ui_messages" not in insp.get_table_names()
        command.upgrade(cfg, "head")
    finally:
        db.engine.dispose()
