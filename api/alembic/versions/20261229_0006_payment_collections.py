"""Payment collections and participants

Revision ID: 20261229_0006
Revises: 20261225_0005
Create Date: 2026-12-29

"""
from __future__ import annotations

import os
import re
from decimal import Decimal, InvalidOperation

from alembic import op
import sqlalchemy as sa


revision = "20261229_0006"
down_revision = "20261225_0005"
branch_labels = None
depends_on = None

_ZERO_DECIMAL_CURRENCIES = {
    "ADP",
    "ALK",
    "AOK",
    "AON",
    "AOR",
    "BAN",
    "BEC",
    "BEL",
    "BGM",
    "BGO",
    "BIF",
    "BOL",
    "BUK",
    "BYR",
    "CLE",
    "CLP",
    "CSK",
    "DDM",
    "DJF",
    "ECS",
    "ESA",
    "ESB",
    "ESP",
    "GEK",
    "GNF",
    "GNS",
    "GQE",
    "GWE",
    "ISK",
    "ITL",
    "JPY",
    "KMF",
    "KRH",
    "KRO",
    "KRW",
    "LUC",
    "LUL",
    "MDC",
    "MGF",
    "MKN",
    "MLF",
    "MTP",
    "MVP",
    "MXP",
    "PEI",
    "PTE",
    "PYG",
    "ROL",
    "RWF",
    "SDP",
    "SUR",
    "TJR",
    "TPE",
    "TRL",
    "UGS",
    "UGX",
    "UYI",
    "VND",
    "VNN",
    "VUV",
    "XAF",
    "XAG",
    "XAU",
    "XBA",
    "XBB",
    "XBC",
    "XBD",
    "XDR",
    "XEU",
    "XFO",
    "XFU",
    "XOF",
    "XPD",
    "XPF",
    "XPT",
    "XRE",
    "XSU",
    "XTS",
    "XUA",
    "XXX",
    "YDD",
}
_THREE_DECIMAL_CURRENCIES = {
    "BHD",
    "IQD",
    "JOD",
    "KWD",
    "LYD",
    "OMR",
    "TND",
}
_FOUR_DECIMAL_CURRENCIES = {"CLF", "UYW"}


def _currency_exponent(currency: str) -> int:
    if currency in _ZERO_DECIMAL_CURRENCIES:
        return 0
    if currency in _THREE_DECIMAL_CURRENCIES:
        return 3
    if currency in _FOUR_DECIMAL_CURRENCIES:
        return 4
    return 2
_CURRENCY_RE = re.compile(r"^[A-Za-z]{3}$")
_WHITESPACE_RE = re.compile(r"[\s\u00a0\u202f]+")


class _LegacyFeeError(ValueError):
    pass


def _parse_decimal(raw: object, *, allow_percent: bool = False) -> Decimal:
    text = str(raw if raw is not None else "").strip()
    if not text:
        raise _LegacyFeeError("значение не задано")
    if allow_percent and text.endswith("%"):
        text = text[:-1].strip()
    text = _WHITESPACE_RE.sub("", text)
    if not text:
        raise _LegacyFeeError("значение не задано")
    if "," in text and "." in text:
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif "," in text:
        text = text.replace(",", ".")
    try:
        value = Decimal(text)
    except InvalidOperation as exc:
        raise _LegacyFeeError(f"некорректное число: {raw!r}") from exc
    if not value.is_finite():
        raise _LegacyFeeError(f"некорректное число: {raw!r}")
    return value


def _setting_value(bind: sa.Connection, key: str) -> object:
    return bind.execute(
        sa.text("SELECT value FROM settings WHERE key = :key"),
        {"key": key},
    ).scalar()


def _load_legacy_fee(bind: sa.Connection) -> dict[str, object]:
    amount_raw = _setting_value(bind, "guest_fee_amount")
    if amount_raw is None or not str(amount_raw).strip():
        amount_raw = os.getenv("GUEST_FEE_AMOUNT")
    if amount_raw is None or not str(amount_raw).strip():
        raise _LegacyFeeError("GUEST_FEE_AMOUNT is not configured")

    tolerance_raw = _setting_value(bind, "guest_fee_tolerance_percent")
    if tolerance_raw is None or not str(tolerance_raw).strip():
        tolerance_raw = os.getenv("GUEST_FEE_TOLERANCE_PERCENT")
    if tolerance_raw is None or not str(tolerance_raw).strip():
        tolerance_raw = "10"

    currency_raw = os.getenv("GUEST_FEE_CURRENCY")
    if currency_raw is None or not str(currency_raw).strip():
        currency_raw = "KZT"
    currency_raw = str(currency_raw).strip()
    if not _CURRENCY_RE.fullmatch(currency_raw):
        raise _LegacyFeeError("GUEST_FEE_CURRENCY must be a 3-letter code")
    currency = currency_raw.upper()

    amount = _parse_decimal(amount_raw)
    if amount <= 0:
        raise _LegacyFeeError("GUEST_FEE_AMOUNT must be positive")
    exponent = _currency_exponent(currency)
    scaled = amount * (Decimal(10) ** exponent)
    if scaled != scaled.to_integral_value():
        raise _LegacyFeeError(
            "GUEST_FEE_AMOUNT has too many decimal places for currency"
        )
    amount_minor = int(scaled)
    if amount_minor <= 0:
        raise _LegacyFeeError("GUEST_FEE_AMOUNT must be positive")

    tolerance = _parse_decimal(tolerance_raw, allow_percent=True)
    if tolerance < 0 or tolerance >= 50:
        raise _LegacyFeeError(
            "GUEST_FEE_TOLERANCE_PERCENT must be in [0, 50)"
        )
    return {
        "amount_minor": amount_minor,
        "currency": currency,
        "tolerance": tolerance,
    }


def upgrade() -> None:
    op.create_table(
        "payment_collections",
        sa.Column(
            "id", sa.Integer(), primary_key=True, autoincrement=True
        ),
        sa.Column("title", sa.String(length=128), nullable=False),
        sa.Column("fee_amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("tolerance_percent", sa.Numeric(5, 2), nullable=False),
        sa.Column(
            "reminders_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column("created_by", sa.BigInteger(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
        sa.CheckConstraint(
            "fee_amount_minor > 0",
            name="ck_payment_collections_fee_positive",
        ),
        sa.CheckConstraint(
            "tolerance_percent >= 0 AND tolerance_percent < 50",
            name="ck_payment_collections_tolerance_range",
        ),
    )
    op.create_table(
        "collection_participants",
        sa.Column(
            "collection_id",
            sa.Integer(),
            sa.ForeignKey("payment_collections.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
    )
    op.create_index(
        "ix_collection_participants_user_id",
        "collection_participants",
        ["user_id"],
    )

    bind = op.get_bind()
    payments_count = int(
        bind.execute(sa.text("SELECT COUNT(*) FROM guest_payments")).scalar()
        or 0
    )
    try:
        fee = _load_legacy_fee(bind)
    except _LegacyFeeError as exc:
        if payments_count:
            raise RuntimeError(
                "Cannot migrate guest_payments to payment collections: "
                f"{exc}"
            ) from exc
        fee = None

    collection_id: int | None = None
    if fee is not None:
        collections_table = sa.table(
            "payment_collections",
            sa.column("title", sa.String),
            sa.column("fee_amount_minor", sa.BigInteger),
            sa.column("currency", sa.String),
            sa.column("tolerance_percent", sa.Numeric(5, 2)),
            sa.column("reminders_enabled", sa.Boolean),
        )
        bind.execute(
            collections_table.insert().values(
                title="Дом",
                fee_amount_minor=fee["amount_minor"],
                currency=fee["currency"],
                tolerance_percent=fee["tolerance"],
                reminders_enabled=True,
            )
        )
        collection_id = int(
            bind.execute(
                sa.text(
                    "SELECT id FROM payment_collections ORDER BY id LIMIT 1"
                )
            ).scalar_one()
        )

    op.add_column(
        "guest_payments",
        sa.Column("collection_id", sa.Integer(), nullable=True),
    )
    if collection_id is not None:
        bind.execute(
            sa.text(
                "UPDATE guest_payments SET collection_id = :cid"
            ),
            {"cid": collection_id},
        )
    remaining = int(
        bind.execute(
            sa.text(
                "SELECT COUNT(*) FROM guest_payments "
                "WHERE collection_id IS NULL"
            )
        ).scalar()
        or 0
    )
    if remaining:
        raise RuntimeError(
            "Cannot migrate guest_payments: collection_id is still NULL"
        )

    op.drop_index(
        "uq_guest_payments_active_second_user",
        table_name="guest_payments",
    )
    op.drop_index(
        "uq_guest_payments_active_user",
        table_name="guest_payments",
    )
    with op.batch_alter_table("guest_payments") as batch_op:
        batch_op.alter_column(
            "collection_id",
            existing_type=sa.Integer(),
            nullable=False,
        )
        batch_op.create_foreign_key(
            "fk_guest_payments_collection_id",
            "payment_collections",
            ["collection_id"],
            ["id"],
            ondelete="RESTRICT",
        )

    op.create_index(
        "ix_guest_payments_collection_id",
        "guest_payments",
        ["collection_id"],
    )
    op.create_index(
        "uq_guest_payments_active_user",
        "guest_payments",
        ["collection_id", "user_id"],
        unique=True,
        sqlite_where=sa.text("cancelled_at IS NULL"),
        postgresql_where=sa.text("cancelled_at IS NULL"),
    )
    op.create_index(
        "uq_guest_payments_active_second_user",
        "guest_payments",
        ["collection_id", "second_user_id"],
        unique=True,
        sqlite_where=sa.text(
            "cancelled_at IS NULL AND second_user_id IS NOT NULL"
        ),
        postgresql_where=sa.text(
            "cancelled_at IS NULL AND second_user_id IS NOT NULL"
        ),
    )

    if collection_id is not None:
        bind.execute(
            sa.text(
                "INSERT INTO collection_participants (collection_id, user_id) "
                "SELECT :cid, id FROM users"
            ),
            {"cid": collection_id},
        )
    bind.execute(
        sa.text(
            "DELETE FROM settings WHERE key IN "
            "('guest_fee_amount', 'guest_fee_tolerance_percent')"
        )
    )


def downgrade() -> None:
    bind = op.get_bind()
    home = bind.execute(
        sa.text(
            "SELECT id, fee_amount_minor, currency, tolerance_percent "
            "FROM payment_collections ORDER BY id LIMIT 1"
        )
    ).first()
    if home is not None:
        home_id = int(home[0])
        other_payments = int(
            bind.execute(
                sa.text(
                    "SELECT COUNT(*) FROM guest_payments "
                    "WHERE collection_id <> :home"
                ),
                {"home": home_id},
            ).scalar()
            or 0
        )
        if other_payments:
            raise RuntimeError(
                "Cannot downgrade: payments exist in collections other than "
                "the migrated «Дом» collection"
            )
    else:
        any_payments = int(
            bind.execute(
                sa.text("SELECT COUNT(*) FROM guest_payments")
            ).scalar()
            or 0
        )
        if any_payments:
            raise RuntimeError(
                "Cannot downgrade: guest_payments require a payment "
                "collection"
            )

    op.drop_index(
        "uq_guest_payments_active_second_user",
        table_name="guest_payments",
    )
    op.drop_index(
        "uq_guest_payments_active_user",
        table_name="guest_payments",
    )
    op.drop_index(
        "ix_guest_payments_collection_id",
        table_name="guest_payments",
    )
    with op.batch_alter_table("guest_payments") as batch_op:
        batch_op.drop_constraint(
            "fk_guest_payments_collection_id", type_="foreignkey"
        )
        batch_op.drop_column("collection_id")

    op.create_index(
        "uq_guest_payments_active_user",
        "guest_payments",
        ["user_id"],
        unique=True,
        sqlite_where=sa.text("cancelled_at IS NULL"),
        postgresql_where=sa.text("cancelled_at IS NULL"),
    )
    op.create_index(
        "uq_guest_payments_active_second_user",
        "guest_payments",
        ["second_user_id"],
        unique=True,
        sqlite_where=sa.text("cancelled_at IS NULL"),
        postgresql_where=sa.text("cancelled_at IS NULL"),
    )

    if home is not None:
        fee_minor = int(home[1])
        currency = str(home[2]).upper()
        exponent = _currency_exponent(currency)
        amount_value = (
            Decimal(fee_minor) / (Decimal(10) ** exponent)
        ).normalize()
        tolerance_value = Decimal(str(home[3])).normalize()
        amount_text = format(amount_value, "f")
        tolerance_text = format(tolerance_value, "f")
        bind.execute(
            sa.text("DELETE FROM settings WHERE key = :key"),
            {"key": "guest_fee_amount"},
        )
        bind.execute(
            sa.text(
                "INSERT INTO settings (key, value) VALUES (:key, :value)"
            ),
            {"key": "guest_fee_amount", "value": amount_text},
        )
        bind.execute(
            sa.text("DELETE FROM settings WHERE key = :key"),
            {"key": "guest_fee_tolerance_percent"},
        )
        bind.execute(
            sa.text(
                "INSERT INTO settings (key, value) VALUES (:key, :value)"
            ),
            {
                "key": "guest_fee_tolerance_percent",
                "value": tolerance_text,
            },
        )

    bind.execute(sa.text("DELETE FROM collection_participants"))
    op.drop_index(
        "ix_collection_participants_user_id",
        table_name="collection_participants",
    )
    op.drop_table("collection_participants")
    op.drop_table("payment_collections")
