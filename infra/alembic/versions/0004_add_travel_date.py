"""Add guests.travel_date: the day the guest leaves their origin for the base town.

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-08
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("guests", sa.Column("travel_date", sa.Date(), nullable=True))


def downgrade() -> None:
    op.drop_column("guests", "travel_date")
