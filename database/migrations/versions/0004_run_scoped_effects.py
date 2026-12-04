"""Scope provider jobs/effects to an optional control-plane run.

Revision ID: 0004_run_scoped_effects
Revises: 0003_target_discovery_metadata
"""

from __future__ import annotations

from alembic import op

revision = "0004_run_scoped_effects"
down_revision = "0003_target_discovery_metadata"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE provider.refund_jobs ADD COLUMN IF NOT EXISTS run_id TEXT")
    op.execute("ALTER TABLE provider.refund_effects ADD COLUMN IF NOT EXISTS run_id TEXT")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_provider_refund_job_run "
        "ON provider.refund_jobs(run_id, refund_case_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_provider_refund_effect_run "
        "ON provider.refund_effects(run_id, refund_case_id)"
    )
    # Column grants are applied by database/roles.sql after migrations; do not
    # make the migration depend on application roles existing yet.


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS provider.ix_provider_refund_effect_run")
    op.execute("DROP INDEX IF EXISTS provider.ix_provider_refund_job_run")
    op.execute("ALTER TABLE provider.refund_effects DROP COLUMN IF EXISTS run_id")
    op.execute("ALTER TABLE provider.refund_jobs DROP COLUMN IF EXISTS run_id")
