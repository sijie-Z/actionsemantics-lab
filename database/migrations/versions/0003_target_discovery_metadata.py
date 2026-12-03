"""Persist MCP target discovery metadata.

Revision ID: 0003_target_discovery_metadata
Revises: 0002_idempotency_case_scope
"""

from __future__ import annotations

from alembic import op

revision = "0003_target_discovery_metadata"
down_revision = "0002_idempotency_case_scope"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE control.targets "
        "ADD COLUMN IF NOT EXISTS server_name TEXT, "
        "ADD COLUMN IF NOT EXISTS server_version TEXT, "
        "ADD COLUMN IF NOT EXISTS protocol_version TEXT, "
        "ADD COLUMN IF NOT EXISTS capabilities JSONB NOT NULL DEFAULT '{}'::jsonb, "
        "ADD COLUMN IF NOT EXISTS instructions TEXT, "
        "ADD COLUMN IF NOT EXISTS last_seen_at TIMESTAMPTZ, "
        "ADD COLUMN IF NOT EXISTS last_probe_error TEXT, "
        "ADD COLUMN IF NOT EXISTS probe_count INTEGER NOT NULL DEFAULT 0"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE control.targets "
        "DROP COLUMN IF EXISTS server_name, "
        "DROP COLUMN IF EXISTS server_version, "
        "DROP COLUMN IF EXISTS protocol_version, "
        "DROP COLUMN IF EXISTS capabilities, "
        "DROP COLUMN IF EXISTS instructions, "
        "DROP COLUMN IF EXISTS last_seen_at, "
        "DROP COLUMN IF EXISTS last_probe_error, "
        "DROP COLUMN IF EXISTS probe_count"
    )
