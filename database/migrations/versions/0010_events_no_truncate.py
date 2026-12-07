"""Reject TRUNCATE on the append-only run event ledger.

Revision ID: 0010_events_no_truncate
Revises: 0009_event_append_only

``0009_event_append_only`` uses row-level BEFORE UPDATE/DELETE triggers, which
do not fire for TRUNCATE. The owner role could therefore erase a run's entire
evidence history with one statement. A statement-level BEFORE TRUNCATE trigger
closes that path.
"""

from __future__ import annotations

from alembic import op

revision = "0010_events_no_truncate"
down_revision = "0009_event_append_only"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION control.prevent_run_event_truncate() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'control.run_events is append-only: TRUNCATE is not permitted';
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute("DROP TRIGGER IF EXISTS trg_run_events_no_truncate ON control.run_events")
    op.execute(
        """
        CREATE TRIGGER trg_run_events_no_truncate
        BEFORE TRUNCATE ON control.run_events
        FOR EACH STATEMENT EXECUTE FUNCTION control.prevent_run_event_truncate()
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_run_events_no_truncate ON control.run_events")
    op.execute("DROP FUNCTION IF EXISTS control.prevent_run_event_truncate()")
