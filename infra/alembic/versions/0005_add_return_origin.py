"""Add guests.return_origin: the city the return trip starts from (None means the base town).

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-08
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("guests", sa.Column("return_origin", sa.String(255), nullable=True))


def downgrade() -> None:
    op.drop_column("guests", "return_origin")
