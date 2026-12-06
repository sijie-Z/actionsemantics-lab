"""Apply Alembic, roles and the deterministic local seed for Compose."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import psycopg
from alembic import command
from alembic.config import Config

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.runtime.run_db import (
    create_empty_run_template,
    drop_run_template,
    profile_enabled,
    run_template_url,
)


def _migrate(url: str) -> None:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "database/migrations"))
    config.set_main_option("sqlalchemy.url", url)
    previous = os.environ.get("MIGRATION_DATABASE_URL")
    os.environ["MIGRATION_DATABASE_URL"] = url
    try:
        command.upgrade(config, "head")
    finally:
        if previous is None:
            os.environ.pop("MIGRATION_DATABASE_URL", None)
        else:
            os.environ["MIGRATION_DATABASE_URL"] = previous


def _schema_version(url: str) -> str | None:
    with (
        psycopg.connect(url.replace("postgresql+psycopg://", "postgresql://")) as conn,
        conn.cursor() as cur,
    ):
        try:
            cur.execute("SELECT version_num FROM alembic_version")
        except psycopg.errors.UndefinedTable:
            return None
        row = cur.fetchone()
    return str(row[0]) if row else None


def _seed(url: str) -> None:
    with (
        psycopg.connect(
            url.replace("postgresql+psycopg://", "postgresql://"), autocommit=True
        ) as conn,
        conn.cursor() as cur,
    ):
        cur.execute((ROOT / "database/roles.sql").read_text(encoding="utf-8"))
        cur.execute((ROOT / "database/seed/seed_gate1.sql").read_text(encoding="utf-8"))


def _ensure_template(base_url: str) -> None:
    os.environ["RUN_DATABASE_ADMIN_URL"] = base_url
    created = create_empty_run_template(base_url)
    template_url = run_template_url(base_url)
    if not created:
        base_version = _schema_version(base_url)
        template_version = _schema_version(template_url)
        if template_version == base_version:
            return
        if os.environ.get("ASL_RUN_TEMPLATE_REFRESH") != "1":
            raise RuntimeError(
                "asl_run_template schema does not match the migrated database; "
                "stop the stack and re-run bootstrap with ASL_RUN_TEMPLATE_REFRESH=1"
            )
        drop_run_template(base_url)
        if not create_empty_run_template(base_url):
            raise RuntimeError("could not recreate asl_run_template")
    _migrate(template_url)
    _seed(template_url)


def main() -> None:
    migration_url = os.environ["MIGRATION_DATABASE_URL"]
    _migrate(migration_url)
    bootstrap_url = migration_url.replace("postgresql+psycopg://", "postgresql://")
    _seed(bootstrap_url)
    if profile_enabled():
        _ensure_template(bootstrap_url)
        print("per-run database template ready")
    print("database migrated, roles applied and Gate 1 seed loaded")


if __name__ == "__main__":
    main()
