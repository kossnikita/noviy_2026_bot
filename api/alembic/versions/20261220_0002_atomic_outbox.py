"""Atomicity/outbox constraints and cleanup fields

Revision ID: 20261220_0002
Revises: 20261220_0001
Create Date: 2026-12-20

"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20261220_0002"
down_revision = "20261220_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "app_locks",
        sa.Column("key", sa.String(length=255), primary_key=True),
    )

    op.create_table(
        "delivery_jobs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("kind", sa.String(length=64), nullable=False),
        sa.Column("dedup_key", sa.String(length=255), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column(
            "status",
            sa.String(length=32),
            nullable=False,
            server_default="pending",
        ),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "available_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column("claimed_at", sa.DateTime(), nullable=True),
        sa.Column("lease_until", sa.DateTime(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.UniqueConstraint(
            "dedup_key", name="uq_delivery_jobs_dedup_key"
        ),
    )
    op.create_index(
        "ix_delivery_jobs_kind_status",
        "delivery_jobs",
        ["kind", "status"],
    )
    op.create_index(
        "ix_delivery_jobs_available_at", "delivery_jobs", ["available_at"]
    )
    op.create_index(
        "ix_delivery_jobs_lease_until", "delivery_jobs", ["lease_until"]
    )

    op.add_column(
        "voucher_messages",
        sa.Column("cleanup_claimed_at", sa.DateTime(), nullable=True),
    )
    op.add_column(
        "voucher_messages",
        sa.Column("cleanup_lease_until", sa.DateTime(), nullable=True),
    )
    op.add_column(
        "voucher_messages",
        sa.Column(
            "cleanup_attempts",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )
    op.add_column(
        "voucher_messages",
        sa.Column("last_cleanup_error", sa.Text(), nullable=True),
    )

    # Deduplicate existing photos before enforcing uniqueness by name.
    op.execute(
        sa.text(
            "DELETE FROM photos WHERE id NOT IN "
            "(SELECT MIN(id) FROM photos GROUP BY name)"
        )
    )
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.create_index(
            "uq_photos_name", "photos", ["name"], unique=True
        )
    else:
        op.create_unique_constraint("uq_photos_name", "photos", ["name"])

    with op.batch_alter_table("vouchers") as batch_op:
        batch_op.create_check_constraint(
            "ck_vouchers_use_count_ge_0", "use_count >= 0"
        )
        batch_op.create_check_constraint(
            "ck_vouchers_total_games_ge_1", "total_games >= 1"
        )
        batch_op.create_check_constraint(
            "ck_vouchers_use_le_total", "use_count <= total_games"
        )


def downgrade() -> None:
    with op.batch_alter_table("vouchers") as batch_op:
        batch_op.drop_constraint(
            "ck_vouchers_use_le_total", type_="check"
        )
        batch_op.drop_constraint(
            "ck_vouchers_total_games_ge_1", type_="check"
        )
        batch_op.drop_constraint(
            "ck_vouchers_use_count_ge_0", type_="check"
        )

    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.drop_index("uq_photos_name", table_name="photos")
    else:
        op.drop_constraint("uq_photos_name", "photos", type_="unique")

    op.drop_column("voucher_messages", "last_cleanup_error")
    op.drop_column("voucher_messages", "cleanup_attempts")
    op.drop_column("voucher_messages", "cleanup_lease_until")
    op.drop_column("voucher_messages", "cleanup_claimed_at")

    op.drop_index(
        "ix_delivery_jobs_lease_until", table_name="delivery_jobs"
    )
    op.drop_index(
        "ix_delivery_jobs_available_at", table_name="delivery_jobs"
    )
    op.drop_index(
        "ix_delivery_jobs_kind_status", table_name="delivery_jobs"
    )
    op.drop_table("delivery_jobs")
    op.drop_table("app_locks")
