from __future__ import annotations

import hashlib
from decimal import Decimal

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError

from core.bootstrap import bootstrap
from core.context import build_services
from core.db import create_db
from core.errors import ServiceError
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
        from core.models import Base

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
                text("SELECT blackout, paused, phase, chat_media FROM td_screen_state WHERE id=1")
            ).one()
            assert tuple(state) == (0, 0, "auto", 1)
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
        command.upgrade(cfg, "20261225_0005")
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
    finally:
        db.engine.dispose()


def _prepare_0005(tmp_path, monkeypatch, name: str):
    db_path = tmp_path / name
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setenv("DATABASE_URL", "")
    for key in (
        "GUEST_FEE_AMOUNT",
        "GUEST_FEE_CURRENCY",
        "GUEST_FEE_TOLERANCE_PERCENT",
    ):
        monkeypatch.delenv(key, raising=False)
    cfg = _alembic_cfg()
    command.upgrade(cfg, "20261225_0005")
    db = create_db(database_url="", db_path=str(db_path))
    return cfg, db


def test_migration_0006_backfills_home_from_settings_over_env(
    tmp_path, monkeypatch
):
    cfg, db = _prepare_0005(
        tmp_path, monkeypatch, "collections_settings.sqlite3"
    )
    monkeypatch.setenv("GUEST_FEE_AMOUNT", "5000")
    monkeypatch.setenv("GUEST_FEE_CURRENCY", "USD")
    monkeypatch.setenv("GUEST_FEE_TOLERANCE_PERCENT", "5")
    try:
        with db.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO users (id, username, first_name, is_admin, "
                    "is_blacklisted) VALUES "
                    "(1, 'admin', 'Admin', 1, 0), (2, 'guest', 'Guest', 0, 0)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO settings (key, value) VALUES "
                    "('guest_fee_amount', '7 500,50'), "
                    "('guest_fee_tolerance_percent', '12,5')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO guest_payments "
                    "(user_id, amount_minor, currency, guests_covered, "
                    "source, created_at) VALUES "
                    "(2, 750050, 'KZT', 1, 'manual', CURRENT_TIMESTAMP)"
                )
            )

        command.upgrade(cfg, "head")

        insp = inspect(db.engine)
        assert "payment_collections" in insp.get_table_names()
        assert "collection_participants" in insp.get_table_names()
        with db.engine.begin() as conn:
            collections = conn.execute(
                text(
                    "SELECT id, title, fee_amount_minor, currency, "
                    "tolerance_percent, reminders_enabled "
                    "FROM payment_collections"
                )
            ).all()
            assert len(collections) == 1
            collection_id = int(collections[0][0])
            assert collections[0][1] == "Дом"
            assert int(collections[0][2]) == 750050
            assert collections[0][3] == "USD"
            assert Decimal(str(collections[0][4])) == Decimal("12.5")
            assert bool(collections[0][5]) is True
            participant_ids = [
                int(row[0])
                for row in conn.execute(
                    text(
                        "SELECT user_id FROM collection_participants "
                        "WHERE collection_id = :cid ORDER BY user_id"
                    ),
                    {"cid": collection_id},
                )
            ]
            assert participant_ids == [1, 2]
            payment_cid = conn.execute(
                text("SELECT collection_id FROM guest_payments")
            ).scalar_one()
            assert int(payment_cid) == collection_id
            setting_keys = {
                row[0]
                for row in conn.execute(
                    text("SELECT key FROM settings")
                )
            }
            assert "guest_fee_amount" not in setting_keys
            assert "guest_fee_tolerance_percent" not in setting_keys

        payment_cols = {
            c["name"]: c for c in insp.get_columns("guest_payments")
        }
        assert payment_cols["collection_id"]["nullable"] is False
        indexes = {
            idx["name"]: idx for idx in insp.get_indexes("guest_payments")
        }
        assert indexes["uq_guest_payments_active_user"]["unique"]
        assert "collection_id" in indexes["uq_guest_payments_active_user"][
            "column_names"
        ]
        assert indexes["uq_guest_payments_active_second_user"]["unique"]
        assert "collection_id" in indexes[
            "uq_guest_payments_active_second_user"
        ]["column_names"]
        assert "ix_guest_payments_collection_id" in indexes
    finally:
        db.engine.dispose()


def test_migration_0006_uses_env_fallback_and_default_tolerance(
    tmp_path, monkeypatch
):
    cfg, db = _prepare_0005(tmp_path, monkeypatch, "collections_env.sqlite3")
    monkeypatch.setenv("GUEST_FEE_AMOUNT", "5 000")
    monkeypatch.setenv("GUEST_FEE_CURRENCY", "eur")
    try:
        command.upgrade(cfg, "head")
        with db.engine.begin() as conn:
            row = conn.execute(
                text(
                    "SELECT title, fee_amount_minor, currency, "
                    "tolerance_percent, reminders_enabled "
                    "FROM payment_collections"
                )
            ).one()
            assert row[0] == "Дом"
            assert int(row[1]) == 500000
            assert row[2] == "EUR"
            assert Decimal(str(row[3])) == Decimal("10")
            assert bool(row[4]) is True
    finally:
        db.engine.dispose()


def test_migration_0006_currency_format_and_runtime_validation(
    tmp_path, monkeypatch
):
    cfg, db = _prepare_0005(tmp_path, monkeypatch, "collections_abc.sqlite3")
    monkeypatch.setenv("GUEST_FEE_AMOUNT", "5000")
    monkeypatch.setenv("GUEST_FEE_CURRENCY", "ABC")
    try:
        command.upgrade(cfg, "head")
        with db.engine.begin() as conn:
            collection_id = int(
                conn.execute(
                    text("SELECT id FROM payment_collections")
                ).scalar_one()
            )
            assert (
                conn.execute(
                    text("SELECT currency FROM payment_collections")
                ).scalar_one()
                == "ABC"
            )
        services = build_services(db)
        with pytest.raises(ServiceError) as excinfo:
            services.collections.get_fee_config(collection_id)
        assert excinfo.value.status_code == 422
    finally:
        db.engine.dispose()


@pytest.mark.parametrize(
    ("currency", "amount_raw", "expected_minor", "restored_amount"),
    [
        ("BHD", "5,500", 5500, "5.5"),
        ("CLF", "1,2345", 12345, "1.2345"),
        ("JPY", "5000", 5000, "5000"),
    ],
)
def test_migration_0006_currency_exponents(
    tmp_path,
    monkeypatch,
    currency,
    amount_raw,
    expected_minor,
    restored_amount,
):
    cfg, db = _prepare_0005(
        tmp_path,
        monkeypatch,
        f"collections_{currency.lower()}.sqlite3",
    )
    monkeypatch.setenv("GUEST_FEE_AMOUNT", amount_raw)
    monkeypatch.setenv("GUEST_FEE_CURRENCY", currency)
    try:
        command.upgrade(cfg, "head")
        with db.engine.begin() as conn:
            collection_id = int(
                conn.execute(
                    text("SELECT id FROM payment_collections")
                ).scalar_one()
            )
            row = conn.execute(
                text(
                    "SELECT fee_amount_minor, currency "
                    "FROM payment_collections WHERE id = :cid"
                ),
                {"cid": collection_id},
            ).one()
            assert row[1] == currency
            assert int(row[0]) == expected_minor
        fee = build_services(db).collections.get_fee_config(collection_id)
        assert fee.amount_minor == expected_minor
        assert fee.currency_code == currency

        command.downgrade(cfg, "20261225_0005")
        with db.engine.begin() as conn:
            restored = conn.execute(
                text(
                    "SELECT value FROM settings "
                    "WHERE key = 'guest_fee_amount'"
                )
            ).scalar_one()
        assert restored == restored_amount
    finally:
        db.engine.dispose()


def test_migration_0006_no_config_without_payments_creates_no_collection(
    tmp_path, monkeypatch
):
    cfg, db = _prepare_0005(tmp_path, monkeypatch, "collections_none.sqlite3")
    try:
        with db.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO settings (key, value) VALUES "
                    "('guest_fee_amount', 'not-a-number'), "
                    "('guest_fee_tolerance_percent', '10')"
                )
            )
        command.upgrade(cfg, "head")
        insp = inspect(db.engine)
        assert "payment_collections" in insp.get_table_names()
        assert "collection_participants" in insp.get_table_names()
        with db.engine.begin() as conn:
            assert (
                conn.execute(
                    text("SELECT COUNT(*) FROM payment_collections")
                ).scalar()
                == 0
            )
            assert (
                conn.execute(text("SELECT COUNT(*) FROM settings")).scalar()
                == 0
            )
    finally:
        db.engine.dispose()


def test_migration_0006_payments_without_valid_config_fails(
    tmp_path, monkeypatch
):
    cfg, db = _prepare_0005(
        tmp_path, monkeypatch, "collections_bad_config.sqlite3"
    )
    try:
        with db.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO users (id, username, first_name, is_admin, "
                    "is_blacklisted) VALUES (1, 'u', 'U', 0, 0)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO guest_payments "
                    "(user_id, amount_minor, currency, guests_covered, "
                    "source, created_at) VALUES "
                    "(1, 500000, 'KZT', 1, 'manual', CURRENT_TIMESTAMP)"
                )
            )
        with pytest.raises(Exception, match="Cannot migrate guest_payments"):
            command.upgrade(cfg, "head")
    finally:
        db.engine.dispose()


def test_migration_0006_downgrade_restores_and_blocks_other_collections(
    tmp_path, monkeypatch
):
    cfg, db = _prepare_0005(
        tmp_path, monkeypatch, "collections_downgrade.sqlite3"
    )
    monkeypatch.setenv("GUEST_FEE_AMOUNT", "5000")
    monkeypatch.setenv("GUEST_FEE_CURRENCY", "KZT")
    monkeypatch.setenv("GUEST_FEE_TOLERANCE_PERCENT", "10")
    try:
        with db.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO users (id, username, first_name, is_admin, "
                    "is_blacklisted) VALUES (1, 'u', 'U', 0, 0)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO guest_payments "
                    "(user_id, amount_minor, currency, guests_covered, "
                    "source, created_at) VALUES "
                    "(1, 500000, 'KZT', 1, 'manual', CURRENT_TIMESTAMP)"
                )
            )
        command.upgrade(cfg, "head")
        with db.engine.begin() as conn:
            home_id = int(
                conn.execute(
                    text("SELECT id FROM payment_collections")
                ).scalar_one()
            )
            conn.execute(
                text(
                    "INSERT INTO payment_collections "
                    "(title, fee_amount_minor, currency, tolerance_percent, "
                    "reminders_enabled) VALUES "
                    "('Второй', 100000, 'USD', 5, 0)"
                )
            )
            second_id = int(
                conn.execute(
                    text(
                        "SELECT id FROM payment_collections "
                        "WHERE title = 'Второй'"
                    )
                ).scalar_one()
            )
            conn.execute(
                text(
                    "INSERT INTO guest_payments "
                    "(collection_id, user_id, amount_minor, currency, "
                    "guests_covered, source, created_at) VALUES "
                    "(:cid, 1, 100000, 'USD', 1, 'manual', "
                    "CURRENT_TIMESTAMP)"
                ),
                {"cid": second_id},
            )

        with pytest.raises(Exception, match="other than"):
            command.downgrade(cfg, "20261225_0005")

        with db.engine.begin() as conn:
            conn.execute(
                text("DELETE FROM guest_payments WHERE collection_id = :cid"),
                {"cid": second_id},
            )
        command.downgrade(cfg, "20261225_0005")
        insp = inspect(db.engine)
        assert "payment_collections" not in insp.get_table_names()
        assert "collection_participants" not in insp.get_table_names()
        cols = {c["name"] for c in insp.get_columns("guest_payments")}
        assert "collection_id" not in cols
        with db.engine.begin() as conn:
            restored = dict(
                conn.execute(
                    text("SELECT key, value FROM settings")
                ).all()
            )
            assert restored["guest_fee_amount"] == "5000"
            assert restored["guest_fee_tolerance_percent"] == "10"
            assert (
                conn.execute(
                    text("SELECT COUNT(*) FROM guest_payments")
                ).scalar()
                == 1
            )
        assert home_id == 1

        command.upgrade(cfg, "head")
        with db.engine.begin() as conn:
            row = conn.execute(
                text(
                    "SELECT title, fee_amount_minor, currency, "
                    "tolerance_percent, reminders_enabled "
                    "FROM payment_collections"
                )
            ).one()
            assert row[0] == "Дом"
            assert int(row[1]) == 500000
            assert row[2] == "KZT"
            assert bool(row[4]) is True
    finally:
        db.engine.dispose()
