"""Guest payments and admin UI tracking

Revision ID: 20261225_0005
Revises: 20261220_0004
Create Date: 2026-12-25

"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20261225_0005"
down_revision = "20261220_0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "guest_payments",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("second_user_id", sa.BigInteger(), nullable=True),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column(
            "guests_covered",
            sa.Integer(),
            nullable=False,
            server_default="1",
        ),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("payer_details", sa.Text(), nullable=True),
        sa.Column("created_by", sa.BigInteger(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
        sa.Column("cancelled_at", sa.DateTime(), nullable=True),
        sa.Column("cancelled_by", sa.BigInteger(), nullable=True),
        sa.CheckConstraint(
            "guests_covered IN (1, 2)",
            name="ck_guest_payments_guests_covered",
        ),
        sa.CheckConstraint(
            "second_user_id IS NULL OR "
            "(guests_covered = 2 AND second_user_id <> user_id)",
            name="ck_guest_payments_second_user",
        ),
        sa.CheckConstraint(
            "source IN ('pdf', 'manual')",
            name="ck_guest_payments_source",
        ),
    )
    op.create_index(
        "ix_guest_payments_user_id",
        "guest_payments",
        ["user_id"],
    )
    op.create_index(
        "ix_guest_payments_second_user_id",
        "guest_payments",
        ["second_user_id"],
    )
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

    op.create_table(
        "guest_payment_ui_messages",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("admin_id", sa.BigInteger(), nullable=False),
        sa.Column("chat_id", sa.BigInteger(), nullable=False),
        sa.Column("message_id", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column(
            "attempts",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
    )
    op.create_index(
        "uq_guest_payment_ui_messages_chat_message",
        "guest_payment_ui_messages",
        ["chat_id", "message_id"],
        unique=True,
    )
    op.create_index(
        "ix_guest_payment_ui_messages_admin_id",
        "guest_payment_ui_messages",
        ["admin_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_guest_payment_ui_messages_admin_id",
        table_name="guest_payment_ui_messages",
    )
    op.drop_index(
        "uq_guest_payment_ui_messages_chat_message",
        table_name="guest_payment_ui_messages",
    )
    op.drop_table("guest_payment_ui_messages")

    op.drop_index(
        "uq_guest_payments_active_second_user",
        table_name="guest_payments",
    )
    op.drop_index("uq_guest_payments_active_user", table_name="guest_payments")
    op.drop_index("ix_guest_payments_second_user_id", table_name="guest_payments")
    op.drop_index("ix_guest_payments_user_id", table_name="guest_payments")
    op.drop_table("guest_payments")
