"""Add destinations table for curated travel recommendations.

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-22
"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "destinations",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("slug", sa.String(64), nullable=False, unique=True),
        sa.Column("summary_es", sa.Text, nullable=False),
        sa.Column("summary_en", sa.Text, nullable=False),
        sa.Column("distance_note", sa.String(500), nullable=False),
        sa.Column("car_note_es", sa.Text, nullable=False),
        sa.Column("car_note_en", sa.Text, nullable=False),
        sa.Column("highlights_es", sa.Text, nullable=False),
        sa.Column("highlights_en", sa.Text, nullable=False),
        sa.Column("gastronomy_es", sa.Text, nullable=False),
        sa.Column("gastronomy_en", sa.Text, nullable=False),
        sa.Column("restaurants_es", sa.Text, nullable=False),
        sa.Column("restaurants_en", sa.Text, nullable=False),
        sa.Column("duration_note_es", sa.String(500), nullable=False),
        sa.Column("duration_note_en", sa.String(500), nullable=False),
        sa.Column("display_order", sa.Integer, nullable=False, server_default="0"),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_table("destinations")
