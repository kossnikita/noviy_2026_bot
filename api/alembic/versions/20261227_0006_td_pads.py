"""TouchDesigner pads on/off state

Revision ID: 20261227_0006
Revises: 20261225_0005
Create Date: 2026-12-27

"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20261227_0006"
down_revision = "20261225_0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "td_screen_state",
        sa.Column(
            "pads",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
    )


def downgrade() -> None:
    op.drop_column("td_screen_state", "pads")
