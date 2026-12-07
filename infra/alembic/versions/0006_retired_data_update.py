"""A data update that no longer does anything.

It edited curated wedding content, which now lives in the wedding folder and is loaded by
the seed. The revision stays so that the migration chain is unchanged.

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-22
"""

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
