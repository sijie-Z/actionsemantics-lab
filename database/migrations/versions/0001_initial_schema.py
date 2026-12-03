"""Initial PostgreSQL schema.

This revision reconciles the reviewed database/schema.sql snapshot into Alembic.
The snapshot remains the reviewed reference; this revision is the executable
schema writer for a fresh database. Do not run schema.sql as a second writer
once this revision exists.
"""

from __future__ import annotations

from pathlib import Path

from alembic import op

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    schema_path = Path(__file__).resolve().parents[2] / "schema.sql"
    schema_sql = schema_path.read_text(encoding="utf-8")
    op.get_bind().exec_driver_sql(schema_sql)


def downgrade() -> None:
    op.execute("DROP SCHEMA IF EXISTS control CASCADE")
    op.execute("DROP SCHEMA IF EXISTS business CASCADE")
    op.execute("DROP SCHEMA IF EXISTS provider CASCADE")
