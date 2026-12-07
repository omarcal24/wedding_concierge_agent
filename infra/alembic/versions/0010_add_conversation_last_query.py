"""Add conversations.last_query so follow-up questions can be understood.

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-29
"""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("conversations", sa.Column("last_query", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("conversations", "last_query")
