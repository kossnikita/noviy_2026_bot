"""Initial schema

Revision ID: 20261220_0001
Revises:
Create Date: 2026-12-20

"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20261220_0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("username", sa.String(), nullable=True),
        sa.Column("first_name", sa.String(), nullable=True),
        sa.Column("last_name", sa.String(), nullable=True),
        sa.Column(
            "is_admin",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        sa.Column(
            "is_blacklisted",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        sa.Column(
            "registered_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "last_active",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
    )

    op.create_table(
        "chats",
        sa.Column("chat_id", sa.BigInteger(), primary_key=True),
        sa.Column("type", sa.String(), nullable=False),
        sa.Column("title", sa.String(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
    )

    op.create_table(
        "blacklist",
        sa.Column("tag", sa.String(), primary_key=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
    )

    op.create_table(
        "settings",
        sa.Column("key", sa.String(), primary_key=True),
        sa.Column("value", sa.Text(), nullable=True),
    )

    op.create_table(
        "spotify_tracks",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("spotify_id", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("artist", sa.String(), nullable=False),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("added_by", sa.BigInteger(), nullable=False),
        sa.Column(
            "added_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.UniqueConstraint("spotify_id", name="uq_spotify_tracks_spotify_id"),
    )

    op.create_table(
        "api_tokens",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("token_hash", sa.String(), nullable=False, unique=True),
        sa.Column("label", sa.String(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("last_used_at", sa.DateTime(), nullable=True),
    )

    op.create_table(
        "slot",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(length=64), nullable=False, unique=True),
        sa.Column("title", sa.String(length=128), nullable=False),
    )

    op.create_table(
        "prize_wins",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "prize_name",
            sa.String(length=64),
            sa.ForeignKey("slot.name", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "won_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
    )

    op.create_table(
        "vouchers",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("code", sa.String(), nullable=False, unique=True),
        sa.Column("user_id", sa.BigInteger(), nullable=True),
        sa.Column("issued_by", sa.BigInteger(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("used_at", sa.DateTime(), nullable=True),
        sa.Column(
            "use_count",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
        sa.Column(
            "total_games",
            sa.Integer(),
            server_default="1",
            nullable=False,
        ),
    )

    op.create_table(
        "voucher_messages",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("voucher_code", sa.String(), nullable=False),
        sa.Column("message_id", sa.Integer(), nullable=False),
        sa.Column(
            "sent_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
    )

    op.create_table(
        "photos",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("added_by", sa.BigInteger(), nullable=False),
        sa.Column(
            "added_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
    )

    op.create_index("ix_prize_wins_user_id", "prize_wins", ["user_id"])
    op.create_index("ix_prize_wins_prize_name", "prize_wins", ["prize_name"])
    op.create_index("ix_vouchers_user_id", "vouchers", ["user_id"])
    op.create_index(
        "ix_voucher_messages_user_code",
        "voucher_messages",
        ["user_id", "voucher_code"],
    )
    op.create_index(
        "ix_voucher_messages_deleted_at",
        "voucher_messages",
        ["deleted_at"],
    )
    op.create_index("ix_photos_added_by", "photos", ["added_by"])


def downgrade() -> None:
    op.drop_index("ix_photos_added_by", table_name="photos")
    op.drop_index(
        "ix_voucher_messages_deleted_at", table_name="voucher_messages"
    )
    op.drop_index(
        "ix_voucher_messages_user_code", table_name="voucher_messages"
    )
    op.drop_index("ix_vouchers_user_id", table_name="vouchers")
    op.drop_index("ix_prize_wins_prize_name", table_name="prize_wins")
    op.drop_index("ix_prize_wins_user_id", table_name="prize_wins")
    op.drop_table("photos")
    op.drop_table("voucher_messages")
    op.drop_table("vouchers")
    op.drop_table("prize_wins")
    op.drop_table("slot")
    op.drop_table("api_tokens")
    op.drop_table("spotify_tracks")
    op.drop_table("settings")
    op.drop_table("blacklist")
    op.drop_table("chats")
    op.drop_table("users")
