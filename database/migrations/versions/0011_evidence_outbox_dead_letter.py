"""Evidence outbox retry budget, dead letters and manual replay.

Adds a per-row next-attempt deadline, a dead-letter state with a reason, and
replay bookkeeping. Delivery remains at-least-once: a dead letter keeps its
payload and ``client_event_id``, so an operator replay reuses control-plane
ingest idempotency instead of creating a second run event.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision = "0011_evidence_outbox_dead_letter"
down_revision = "0010_events_no_truncate"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE provider.evidence_outbox "
        "ADD COLUMN IF NOT EXISTS next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT now()"
    )
    op.execute(
        "ALTER TABLE provider.evidence_outbox "
        "ADD COLUMN IF NOT EXISTS dead_lettered_at TIMESTAMPTZ"
    )
    op.execute(
        "ALTER TABLE provider.evidence_outbox "
        "ADD COLUMN IF NOT EXISTS dead_letter_reason TEXT"
    )
    op.execute(
        "ALTER TABLE provider.evidence_outbox "
        "ADD COLUMN IF NOT EXISTS replay_count INTEGER NOT NULL DEFAULT 0"
    )
    op.execute(
        "ALTER TABLE provider.evidence_outbox "
        "ADD COLUMN IF NOT EXISTS last_replayed_at TIMESTAMPTZ"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_evidence_outbox_retry "
        "ON provider.evidence_outbox (next_attempt_at, id) "
        "WHERE delivered_at IS NULL AND dead_lettered_at IS NULL"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS provider.ix_evidence_outbox_retry")
    op.execute(
        "ALTER TABLE provider.evidence_outbox DROP COLUMN IF EXISTS last_replayed_at"
    )
    op.execute("ALTER TABLE provider.evidence_outbox DROP COLUMN IF EXISTS replay_count")
    op.execute(
        "ALTER TABLE provider.evidence_outbox DROP COLUMN IF EXISTS dead_letter_reason"
    )
    op.execute(
        "ALTER TABLE provider.evidence_outbox DROP COLUMN IF EXISTS dead_lettered_at"
    )
    op.execute(
        "ALTER TABLE provider.evidence_outbox DROP COLUMN IF EXISTS next_attempt_at"
    )
