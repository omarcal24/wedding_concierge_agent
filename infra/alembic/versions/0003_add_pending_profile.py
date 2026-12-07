"""Add guests.pending_profile for confirm-before-save of travel dates.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-08
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("guests", sa.Column("pending_profile", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("guests", "pending_profile")
