"""TouchDesigner WebSocket events, state and media public IDs

Revision ID: 20261220_0004
Revises: 20261220_0003
Create Date: 2026-12-20

"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20261220_0004"
down_revision = "20261220_0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "photos",
        sa.Column("public_id", sa.String(), nullable=True),
    )
    op.add_column(
        "photos",
        sa.Column("tags_json", sa.Text(), nullable=True),
    )
    op.add_column(
        "photos",
        sa.Column("person", sa.String(), nullable=True),
    )
    op.add_column(
        "photos",
        sa.Column("removed_at", sa.DateTime(), nullable=True),
    )
    op.add_column(
        "photos",
        sa.Column("removed_reason", sa.String(), nullable=True),
    )
    op.create_index(
        "uq_photos_public_id",
        "photos",
        ["public_id"],
        unique=True,
    )

    op.create_table(
        "td_events",
        sa.Column("seq", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("type", sa.String(), nullable=False),
        sa.Column("data_json", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
    )
    op.create_index(
        "ix_td_events_type_created_at",
        "td_events",
        ["type", "created_at"],
    )

    op.create_table(
        "td_screen_state",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "blackout",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column(
            "paused",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column(
            "phase",
            sa.String(),
            nullable=False,
            server_default="auto",
        ),
        sa.Column(
            "chat_media",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
        sa.Column("last_status_json", sa.Text(), nullable=True),
        sa.Column("last_status_at", sa.DateTime(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            nullable=True,
            server_default=sa.func.current_timestamp(),
        ),
    )
    state_table = sa.table(
        "td_screen_state",
        sa.column("id", sa.Integer),
        sa.column("blackout", sa.Boolean),
        sa.column("paused", sa.Boolean),
        sa.column("phase", sa.String),
        sa.column("chat_media", sa.Boolean),
    )
    op.bulk_insert(
        state_table,
        [
            {
                "id": 1,
                "blackout": False,
                "paused": False,
                "phase": "auto",
                "chat_media": True,
            }
        ],
    )


def downgrade() -> None:
    op.drop_table("td_screen_state")
    op.drop_index("ix_td_events_type_created_at", table_name="td_events")
    op.drop_table("td_events")
    op.drop_index("uq_photos_public_id", table_name="photos")
    op.drop_column("photos", "removed_reason")
    op.drop_column("photos", "removed_at")
    op.drop_column("photos", "person")
    op.drop_column("photos", "tags_json")
    op.drop_column("photos", "public_id")
