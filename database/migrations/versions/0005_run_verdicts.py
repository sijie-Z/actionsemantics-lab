"""Add append-only run verdicts and the PASS evidence invariant.

Revision ID: 0005_run_verdicts
Revises: 0004_run_scoped_effects
"""

from __future__ import annotations

from alembic import op

revision = "0005_run_verdicts"
down_revision = "0004_run_scoped_effects"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS control.run_verdicts (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            run_id UUID NOT NULL REFERENCES control.runs(id) ON DELETE CASCADE,
            version INTEGER NOT NULL CHECK (version > 0),
            status TEXT NOT NULL CHECK (status IN ('PASS','FAIL','UNKNOWN','ERROR','CANCELLED')),
            reason TEXT NOT NULL DEFAULT 'finalize',
            oracle_snapshot_id UUID REFERENCES control.oracle_snapshots(id) ON DELETE SET NULL,
            event_watermark BIGINT NOT NULL DEFAULT 0 CHECK (event_watermark >= 0),
            contract_hash TEXT,
            issued_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            supersedes_verdict_id UUID REFERENCES control.run_verdicts(id) ON DELETE SET NULL,
            UNIQUE (run_id, version)
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_run_verdicts_run "
        "ON control.run_verdicts(run_id, version DESC)"
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION control.enforce_run_pass_evidence() RETURNS trigger AS $$
        BEGIN
            IF NEW.result = 'PASS' AND NOT EXISTS (
                SELECT 1 FROM control.oracle_snapshots s
                WHERE s.run_id = NEW.id
                  AND s.checkpoint = 'final'
                  AND s.outcome IN ('NOT_DISPATCHED','COMMITTED','FAILED_CONFIRMED','CANCELLED_BEFORE_COMMIT')
                  AND s.confidence IN ('HIGH','MEDIUM')
                  AND COALESCE(s.snapshot_json->>'link_method', 'UNKNOWN') IN ('EXPLICIT','CONTRACT')
            ) THEN
                NEW.result := 'UNKNOWN';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    # Backfill one version-1 verdict for every run that already carries a result
    # or reached a terminal state. Historical PASS rows without authoritative
    # final evidence are downgraded rather than presented as evidence-backed.
    op.execute(
        """
        INSERT INTO control.run_verdicts
            (run_id, version, status, reason, oracle_snapshot_id,
             event_watermark, contract_hash, issued_at)
        SELECT
            r.id,
            1,
            CASE
                WHEN r.result = 'PASS' AND NOT EXISTS (
                    SELECT 1 FROM control.oracle_snapshots s
                    WHERE s.run_id = r.id
                      AND s.checkpoint = 'final'
                      AND s.outcome IN ('NOT_DISPATCHED','COMMITTED','FAILED_CONFIRMED','CANCELLED_BEFORE_COMMIT')
                      AND s.confidence IN ('HIGH','MEDIUM')
                      AND COALESCE(s.snapshot_json->>'link_method', 'UNKNOWN') IN ('EXPLICIT','CONTRACT')
                ) THEN 'UNKNOWN'
                ELSE COALESCE(r.result, 'UNKNOWN')
            END,
            'legacy_backfill',
            (
                SELECT s.id FROM control.oracle_snapshots s
                WHERE s.run_id = r.id AND s.checkpoint = 'final'
                ORDER BY s.observed_at DESC, s.id DESC
                LIMIT 1
            ),
            r.last_sequence,
            (
                SELECT c.content_hash
                FROM control.scenarios sc
                JOIN control.effect_contracts c ON c.id = sc.contract_id
                WHERE sc.id = r.scenario_id
            ),
            COALESCE(r.finished_at, r.created_at, now())
        FROM control.runs r
        WHERE r.result IS NOT NULL
           OR r.state IN ('COMPLETED','FAILED','ERROR','CANCELLED','UNKNOWN')
        ON CONFLICT (run_id, version) DO NOTHING
        """
    )
    op.execute(
        """
        UPDATE control.runs r
        SET result = 'UNKNOWN'
        WHERE r.result = 'PASS'
          AND NOT EXISTS (
              SELECT 1 FROM control.oracle_snapshots s
              WHERE s.run_id = r.id
                AND s.checkpoint = 'final'
                AND s.outcome IN ('NOT_DISPATCHED','COMMITTED','FAILED_CONFIRMED','CANCELLED_BEFORE_COMMIT')
                AND s.confidence IN ('HIGH','MEDIUM')
                AND COALESCE(s.snapshot_json->>'link_method', 'UNKNOWN') IN ('EXPLICIT','CONTRACT')
          )
        """
    )
    op.execute("DROP TRIGGER IF EXISTS trg_run_pass_evidence ON control.runs")
    op.execute(
        """
        CREATE TRIGGER trg_run_pass_evidence
        BEFORE INSERT OR UPDATE ON control.runs
        FOR EACH ROW EXECUTE FUNCTION control.enforce_run_pass_evidence()
        """
    )


def downgrade() -> None:
    # Historical PASS rows downgraded by upgrade() are not restored: doing so
    # would reintroduce the invariant violation this revision removes.
    op.execute("DROP TRIGGER IF EXISTS trg_run_pass_evidence ON control.runs")
    op.execute("DROP FUNCTION IF EXISTS control.enforce_run_pass_evidence()")
    op.execute("DROP TABLE IF EXISTS control.run_verdicts")
