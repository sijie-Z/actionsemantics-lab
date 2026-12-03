"""Scope provider idempotency records to a synthetic refund case.

Revision ID: 0002_idempotency_case_scope
Revises: 0001_initial_schema
"""

from __future__ import annotations

from alembic import op

revision = "0002_idempotency_case_scope"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE provider.idempotency_records ADD COLUMN IF NOT EXISTS refund_case_id TEXT"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE provider.idempotency_records DROP COLUMN IF EXISTS refund_case_id")
