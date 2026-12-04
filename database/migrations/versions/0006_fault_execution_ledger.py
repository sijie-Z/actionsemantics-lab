"""Add a unique fault-execution ledger key for fire idempotency.

Revision ID: 0006_fault_execution_ledger
Revises: 0005_run_verdicts
"""

from __future__ import annotations

from alembic import op

revision = "0006_fault_execution_ledger"
down_revision = "0005_run_verdicts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_fault_executions_run_fault "
        "ON control.fault_executions(run_id, fault_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_fault_executions_run_status "
        "ON control.fault_executions(run_id, status)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS control.ix_fault_executions_run_status")
    op.execute("DROP INDEX IF EXISTS control.ux_fault_executions_run_fault")
