"""Durable producer evidence: capabilities, idempotency and provider outbox.

Revision ID: 0007_producer_evidence
Revises: 0006_fault_execution_ledger
"""

from __future__ import annotations

from alembic import op

revision = "0007_producer_evidence"
down_revision = "0006_fault_execution_ledger"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Per-run producer capabilities are stored as hashes so an API restart or a
    # second API process cannot invalidate evidence that a producer already
    # holds. Revocation is by expiry (or run deletion), not by process memory.
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS control.component_capabilities (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            run_id UUID NOT NULL REFERENCES control.runs(id) ON DELETE CASCADE,
            producer TEXT NOT NULL CHECK (
                producer IN ('mcp_server', 'payment_simulator', 'oracle')
            ),
            token_hash TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            expires_at TIMESTAMPTZ NOT NULL,
            UNIQUE (run_id, producer)
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_component_capabilities_expiry "
        "ON control.component_capabilities(expires_at)"
    )

    # A producer-supplied idempotency key makes component retries append-only
    # without duplicating evidence. The key is scoped by run and producer.
    op.execute("ALTER TABLE control.run_events ADD COLUMN IF NOT EXISTS client_event_id TEXT")
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_run_events_client_event "
        "ON control.run_events(run_id, source_component, client_event_id) "
        "WHERE client_event_id IS NOT NULL"
    )

    # The provider outbox is written in the same transaction as the effect/job
    # state it describes, then delivered at least once after commit. Delivery
    # failures therefore lose no evidence and a crash between commit and POST
    # cannot orphan a durable effect.
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS provider.evidence_channels (
            run_id TEXT PRIMARY KEY,
            evidence_url TEXT NOT NULL,
            token TEXT NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS provider.evidence_outbox (
            id BIGSERIAL PRIMARY KEY,
            run_id TEXT NOT NULL,
            event_type TEXT NOT NULL,
            client_event_id TEXT NOT NULL,
            occurred_at TIMESTAMPTZ NOT NULL,
            payload JSONB NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
            last_error TEXT,
            delivered_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (run_id, client_event_id)
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_evidence_outbox_pending "
        "ON provider.evidence_outbox(id) WHERE delivered_at IS NULL"
    )

    # Read-model refresh is now a durable due time, not only an in-process
    # timer. The sweeper can finish a refresh after a restart.
    op.execute(
        "ALTER TABLE provider.refund_jobs ADD COLUMN IF NOT EXISTS read_model_due_at TIMESTAMPTZ"
    )
    op.execute(
        "ALTER TABLE provider.refund_jobs "
        "ADD COLUMN IF NOT EXISTS read_model_refreshed_at TIMESTAMPTZ"
    )
    op.execute("ALTER TABLE provider.refund_jobs ADD COLUMN IF NOT EXISTS asl_attempt_id TEXT")
    op.execute("ALTER TABLE provider.refund_jobs ADD COLUMN IF NOT EXISTS asl_mcp_request_id TEXT")
    op.execute(
        "ALTER TABLE provider.refund_jobs ADD COLUMN IF NOT EXISTS asl_logical_action_id TEXT"
    )
    op.execute(
        "ALTER TABLE provider.refund_jobs ADD COLUMN IF NOT EXISTS update_read_model "
        "BOOLEAN NOT NULL DEFAULT TRUE"
    )
    op.execute(
        "ALTER TABLE provider.refund_jobs ADD COLUMN IF NOT EXISTS read_model_delay_ms "
        "INTEGER NOT NULL DEFAULT 0 CHECK (read_model_delay_ms >= 0)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_provider_refund_jobs_read_model_due "
        "ON provider.refund_jobs(read_model_due_at) "
        "WHERE read_model_due_at IS NOT NULL AND read_model_refreshed_at IS NULL"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS provider.ix_provider_refund_jobs_read_model_due")
    op.execute("ALTER TABLE provider.refund_jobs DROP COLUMN IF EXISTS read_model_delay_ms")
    op.execute("ALTER TABLE provider.refund_jobs DROP COLUMN IF EXISTS update_read_model")
    op.execute("ALTER TABLE provider.refund_jobs DROP COLUMN IF EXISTS asl_logical_action_id")
    op.execute("ALTER TABLE provider.refund_jobs DROP COLUMN IF EXISTS asl_mcp_request_id")
    op.execute("ALTER TABLE provider.refund_jobs DROP COLUMN IF EXISTS asl_attempt_id")
    op.execute("ALTER TABLE provider.refund_jobs DROP COLUMN IF EXISTS read_model_refreshed_at")
    op.execute("ALTER TABLE provider.refund_jobs DROP COLUMN IF EXISTS read_model_due_at")
    op.execute("DROP TABLE IF EXISTS provider.evidence_outbox")
    op.execute("DROP TABLE IF EXISTS provider.evidence_channels")
    op.execute("DROP INDEX IF EXISTS control.ux_run_events_client_event")
    op.execute("ALTER TABLE control.run_events DROP COLUMN IF EXISTS client_event_id")
    op.execute("DROP INDEX IF EXISTS control.ix_component_capabilities_expiry")
    op.execute("DROP TABLE IF EXISTS control.component_capabilities")
