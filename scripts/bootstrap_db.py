"""Apply Alembic, roles and the deterministic local seed for Compose."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

import psycopg
from alembic import command
from alembic.config import Config

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.runtime.run_db import ensure_run_template, profile_enabled


def main() -> None:
    migration_url = os.environ["MIGRATION_DATABASE_URL"]
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "database/migrations"))
    config.set_main_option("sqlalchemy.url", migration_url)
    command.upgrade(config, "head")
    bootstrap_url = migration_url.replace("postgresql+psycopg://", "postgresql://")
    with psycopg.connect(bootstrap_url, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute((ROOT / "database/roles.sql").read_text(encoding="utf-8"))
        cur.execute((ROOT / "database/seed/seed_gate1.sql").read_text(encoding="utf-8"))
    if profile_enabled():
        os.environ["RUN_DATABASE_ADMIN_URL"] = bootstrap_url
        source_database = urlsplit(bootstrap_url).path.lstrip("/")
        ensure_run_template(source_database, refresh=True)
        print("per-run database template created")
    print("database migrated, roles applied and Gate 1 seed loaded")


if __name__ == "__main__":
    main()
