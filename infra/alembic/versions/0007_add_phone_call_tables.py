"""Add the Phase 3 tables: call requests, attempts, audit events and results.

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-22
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "call_requests",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("guest_id", sa.Integer(), sa.ForeignKey("guests.id"), nullable=False),
        sa.Column("accommodation_id", sa.Integer(), sa.ForeignKey("accommodations.id")),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("language", sa.String(8), nullable=False),
        sa.Column("check_in", sa.Date()),
        sa.Column("check_out", sa.Date()),
        sa.Column("party_size", sa.Integer()),
        sa.Column("rooms", sa.Integer()),
        sa.Column("confirmed_at", sa.DateTime(timezone=True)),
        sa.Column("confirmation_text", sa.Text()),
        sa.Column("confirmation_summary", sa.Text()),
        sa.Column("confirmed_params", sa.JSON()),
        sa.Column("closed_reason", sa.String(255)),
        *_timestamps(),
    )
    op.create_index("ix_call_requests_guest_id", "call_requests", ["guest_id"])
    op.create_index("ix_call_requests_status", "call_requests", ["status"])

    op.create_table(
        "call_attempts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "call_request_id", sa.Integer(), sa.ForeignKey("call_requests.id"), nullable=False
        ),
        sa.Column("provider", sa.String(64), nullable=False),
        sa.Column("provider_call_id", sa.String(128)),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True)),
        sa.Column("ended_reason", sa.String(128)),
        sa.Column("duration_seconds", sa.Integer()),
        *_timestamps(),
    )
    op.create_index("ix_call_attempts_call_request_id", "call_attempts", ["call_request_id"])
    op.create_index("ix_call_attempts_provider_call_id", "call_attempts", ["provider_call_id"])

    op.create_table(
        "call_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "call_request_id", sa.Integer(), sa.ForeignKey("call_requests.id"), nullable=False
        ),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("kind", sa.String(64), nullable=False),
        sa.Column("detail", sa.JSON()),
    )
    op.create_index("ix_call_events_call_request_id", "call_events", ["call_request_id"])

    op.create_table(
        "call_results",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "call_request_id",
            sa.Integer(),
            sa.ForeignKey("call_requests.id"),
            nullable=False,
            unique=True,
        ),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("transcript", sa.JSON()),
        sa.Column("transcript_expires_at", sa.DateTime(timezone=True)),
        sa.Column("delivered_at", sa.DateTime(timezone=True)),
        *_timestamps(),
    )


def downgrade() -> None:
    op.drop_table("call_results")
    op.drop_table("call_events")
    op.drop_table("call_attempts")
    op.drop_table("call_requests")
