"""Operator emergency revocation for run-scoped component capabilities.

Capabilities remain valid until revoked or expired. These columns let an
operator revoke one producer or the whole run without deleting history; the
token hash stays in place for audit, and validation rejects revoked rows.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision = "0012_capability_revocation"
down_revision = "0011_evidence_outbox_dead_letter"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE control.component_capabilities ADD COLUMN IF NOT EXISTS revoked_at TIMESTAMPTZ"
    )
    op.execute(
        "ALTER TABLE control.component_capabilities ADD COLUMN IF NOT EXISTS revoked_by TEXT"
    )
    op.execute(
        "ALTER TABLE control.component_capabilities ADD COLUMN IF NOT EXISTS revoked_reason TEXT"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_component_capabilities_revoked "
        "ON control.component_capabilities(revoked_at) WHERE revoked_at IS NOT NULL"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS control.ix_component_capabilities_revoked")
    op.execute("ALTER TABLE control.component_capabilities DROP COLUMN IF EXISTS revoked_reason")
    op.execute("ALTER TABLE control.component_capabilities DROP COLUMN IF EXISTS revoked_by")
    op.execute("ALTER TABLE control.component_capabilities DROP COLUMN IF EXISTS revoked_at")
