"""Media metadata and dedup fields for photos

Revision ID: 20261220_0003
Revises: 20261220_0002
Create Date: 2026-12-20

"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20261220_0003"
down_revision = "20261220_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "photos",
        sa.Column("file_unique_id", sa.String(), nullable=True),
    )
    op.add_column(
        "photos",
        sa.Column(
            "media_type",
            sa.String(),
            nullable=False,
            server_default="photo",
        ),
    )
    op.add_column(
        "photos",
        sa.Column("mime_type", sa.String(), nullable=True),
    )
    op.add_column(
        "photos",
        sa.Column("width", sa.Integer(), nullable=True),
    )
    op.add_column(
        "photos",
        sa.Column("height", sa.Integer(), nullable=True),
    )
    op.add_column(
        "photos",
        sa.Column("duration", sa.Float(), nullable=True),
    )
    op.add_column(
        "photos",
        sa.Column("source_duration", sa.Float(), nullable=True),
    )
    op.add_column(
        "photos",
        sa.Column("fps", sa.Integer(), nullable=True),
    )
    op.add_column(
        "photos",
        sa.Column("file_size", sa.BigInteger(), nullable=True),
    )
    op.add_column(
        "photos",
        sa.Column("sha256", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "photos",
        sa.Column("media_group_id", sa.String(), nullable=True),
    )
    op.add_column(
        "photos",
        sa.Column("chat_id", sa.BigInteger(), nullable=True),
    )
    op.add_column(
        "photos",
        sa.Column("message_id", sa.Integer(), nullable=True),
    )
    op.add_column(
        "photos",
        sa.Column("caption", sa.Text(), nullable=True),
    )
    op.add_column(
        "photos",
        sa.Column("message_date", sa.DateTime(), nullable=True),
    )
    op.create_index(
        "uq_photos_file_unique_id",
        "photos",
        ["file_unique_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("uq_photos_file_unique_id", table_name="photos")
    op.drop_column("photos", "message_date")
    op.drop_column("photos", "caption")
    op.drop_column("photos", "message_id")
    op.drop_column("photos", "chat_id")
    op.drop_column("photos", "media_group_id")
    op.drop_column("photos", "sha256")
    op.drop_column("photos", "file_size")
    op.drop_column("photos", "fps")
    op.drop_column("photos", "source_duration")
    op.drop_column("photos", "duration")
    op.drop_column("photos", "height")
    op.drop_column("photos", "width")
    op.drop_column("photos", "mime_type")
    op.drop_column("photos", "media_type")
    op.drop_column("photos", "file_unique_id")
