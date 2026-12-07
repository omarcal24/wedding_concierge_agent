"""Add allowed_users whitelist table.

Revision ID: 0002
Revises: 0001
Create Date: 2026-10-07
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001_phase_1_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "allowed_users",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("telegram_user_id", sa.String(64), nullable=False),
        sa.Column("label", sa.String(255), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("telegram_user_id", name="uq_allowed_users_telegram_user_id"),
    )
    op.create_index(
        "ix_allowed_users_telegram_user_id",
        "allowed_users",
        ["telegram_user_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_allowed_users_telegram_user_id", table_name="allowed_users")
    op.drop_table("allowed_users")
