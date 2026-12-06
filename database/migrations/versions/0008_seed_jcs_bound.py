"""Bound run and scenario seeds to the RFC 8785 JCS safe integer maximum.

Revision ID: 0008_seed_jcs_bound
Revises: 0007_producer_evidence

The API has bounded seeds to ``2**53 - 1`` since the replay-integrity batch,
but the database still accepted any BIGINT. Scenario content hashing uses RFC
8785 canonical JSON, which rejects integers outside the IEEE-754 safe range, so
a direct SQL write could create a row that the hash path cannot serialize.

Existing rows outside the range are rejected with a clear message instead of
being silently left unconstrained or rewritten: changing a recorded seed would
change the experiment it identifies.
"""

from __future__ import annotations

from alembic import op

revision = "0008_seed_jcs_bound"
down_revision = "0007_producer_evidence"
branch_labels = None
depends_on = None

_MAX_JCS_SEED = 9_007_199_254_740_991


def upgrade() -> None:
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM control.scenarios
                WHERE seed < 0 OR seed > {_MAX_JCS_SEED}
            ) THEN
                RAISE EXCEPTION
                    'control.scenarios contains a seed outside 0..{_MAX_JCS_SEED}; '
                    'inspect and correct those rows before applying this migration';
            END IF;
            IF EXISTS (
                SELECT 1 FROM control.runs
                WHERE seed < 0 OR seed > {_MAX_JCS_SEED}
            ) THEN
                RAISE EXCEPTION
                    'control.runs contains a seed outside 0..{_MAX_JCS_SEED}; '
                    'inspect and correct those rows before applying this migration';
            END IF;
        END $$;
        """
    )
    # 0001 executes the current schema.sql, so a fresh database already has the
    # named constraints. Older databases carry the original auto-named
    # ``<table>_seed_check``. Drop either form and install one consistently
    # named constraint; this keeps the revision safe on both paths.
    for table in ("scenarios", "runs"):
        op.execute(f"ALTER TABLE control.{table} DROP CONSTRAINT IF EXISTS {table}_seed_check")
        op.execute(f"ALTER TABLE control.{table} DROP CONSTRAINT IF EXISTS ck_{table}_seed_jcs")
        op.execute(
            f"ALTER TABLE control.{table} ADD CONSTRAINT ck_{table}_seed_jcs "
            f"CHECK (seed >= 0 AND seed <= {_MAX_JCS_SEED})"
        )


def downgrade() -> None:
    for table in ("scenarios", "runs"):
        op.execute(f"ALTER TABLE control.{table} DROP CONSTRAINT IF EXISTS ck_{table}_seed_jcs")
        op.execute(f"ALTER TABLE control.{table} DROP CONSTRAINT IF EXISTS {table}_seed_check")
        op.execute(
            f"ALTER TABLE control.{table} ADD CONSTRAINT {table}_seed_check CHECK (seed >= 0)"
        )
