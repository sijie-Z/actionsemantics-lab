"""Enforce append-only run events and monotonic per-run sequence numbers.

Revision ID: 0009_event_append_only
Revises: 0008_seed_jcs_bound

The store allocates ``sequence_no`` by atomically incrementing
``control.runs.last_sequence`` inside the insert transaction, and application
roles have no UPDATE/DELETE grant on ``control.run_events``. These triggers make
the same rules hold for direct SQL writers: events cannot be updated or
deleted, and an insert must use the run's current watermark.

Existing rows are checked first. A mismatch means a prior writer bypassed the
watermark, and silently installing the trigger would make the run unwritable;
the migration names the offending runs instead of rewriting evidence.
"""

from __future__ import annotations

from alembic import op

revision = "0009_event_append_only"
down_revision = "0008_seed_jcs_bound"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM control.runs r
                WHERE r.last_sequence <> COALESCE(
                    (SELECT max(e.sequence_no) FROM control.run_events e
                     WHERE e.run_id = r.id),
                    0
                )
            ) THEN
                RAISE EXCEPTION
                    'control.run_events contains sequence numbers that do not match '
                    'the run watermark; inspect the affected runs before applying this migration';
            END IF;
        END $$;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION control.enforce_run_event_append_only() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'control.run_events is append-only: UPDATE and DELETE are not permitted';
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION control.enforce_run_event_sequence() RETURNS trigger AS $$
        DECLARE
            watermark BIGINT;
        BEGIN
            SELECT last_sequence INTO watermark FROM control.runs WHERE id = NEW.run_id;
            IF watermark IS NULL THEN
                RAISE EXCEPTION 'run event references a run that does not exist';
            END IF;
            IF NEW.sequence_no <> watermark THEN
                RAISE EXCEPTION 'run event sequence must equal the run watermark';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute("DROP TRIGGER IF EXISTS trg_run_events_no_update ON control.run_events")
    op.execute(
        """
        CREATE TRIGGER trg_run_events_no_update
        BEFORE UPDATE ON control.run_events
        FOR EACH ROW EXECUTE FUNCTION control.enforce_run_event_append_only()
        """
    )
    op.execute("DROP TRIGGER IF EXISTS trg_run_events_no_delete ON control.run_events")
    op.execute(
        """
        CREATE TRIGGER trg_run_events_no_delete
        BEFORE DELETE ON control.run_events
        FOR EACH ROW EXECUTE FUNCTION control.enforce_run_event_append_only()
        """
    )
    op.execute("DROP TRIGGER IF EXISTS trg_run_events_sequence ON control.run_events")
    op.execute(
        """
        CREATE TRIGGER trg_run_events_sequence
        BEFORE INSERT ON control.run_events
        FOR EACH ROW EXECUTE FUNCTION control.enforce_run_event_sequence()
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_run_events_sequence ON control.run_events")
    op.execute("DROP TRIGGER IF EXISTS trg_run_events_no_delete ON control.run_events")
    op.execute("DROP TRIGGER IF EXISTS trg_run_events_no_update ON control.run_events")
    op.execute("DROP FUNCTION IF EXISTS control.enforce_run_event_sequence()")
    op.execute("DROP FUNCTION IF EXISTS control.enforce_run_event_append_only()")
