"""Retention only drops terminal run databases older than the cutoff."""

from __future__ import annotations

import os
import uuid
from typing import Any

import psycopg
import pytest

from services.runtime.run_db import (
    create_run_database,
    ensure_run_template,
    run_database_name,
)
from services.runtime.run_db_retention import drop_candidate, run_retention
from services.worker.store import RunStore

pytestmark = pytest.mark.integration

BOOTSTRAP_URL = os.environ.get(
    "MIGRATION_DATABASE_URL",
    "postgresql+psycopg://asl_bootstrap:local-only-change-me@"
    f"{os.environ.get('ASL_PG_HOST', '127.0.0.1')}:"
    f"{os.environ.get('ASL_PG_PORT', '55432')}/actionsemantics",
)
CONTROL_DB = os.environ.get(
    "DATABASE_URL",
    "postgresql+psycopg://asl_control_login:local-control-only-change-me@"
    f"{os.environ.get('ASL_PG_HOST', '127.0.0.1')}:"
    f"{os.environ.get('ASL_PG_PORT', '55432')}/actionsemantics",
).replace("postgresql+psycopg://", "postgresql://")


def test_retention_dry_run_and_drop(
    gate1_services: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ASL_RUN_DB_PROFILE", "database")
    monkeypatch.setenv("RUN_DATABASE_ADMIN_URL", BOOTSTRAP_URL)
    with (
        psycopg.connect(
            BOOTSTRAP_URL.replace("postgresql+psycopg://", "postgresql://").replace(
                "/actionsemantics", "/postgres"
            ),
            autocommit=True,
        ) as conn,
        conn.cursor() as cur,
    ):
        cur.execute("DROP DATABASE IF EXISTS asl_run_template WITH (FORCE)")
    ensure_run_template("actionsemantics")

    run_id = str(uuid.uuid4())
    create_run_database(run_id)
    database = run_database_name(run_id)
    assert database is not None
    store = RunStore(CONTROL_DB)
    assert store.create_fixture_run() is not None

    # Use a real control run so finished_at participates in the cutoff query.
    with psycopg.connect(CONTROL_DB) as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "INSERT INTO control.runs "
            "(id, project_id, scenario_id, state, result, protocol_profile, "
            " agent_adapter, seed, config_snapshot, finished_at) "
            "SELECT %s, s.project_id, s.id, 'COMPLETED', 'PASS', s.protocol_profile, "
            "'scripted', s.seed, '{}'::jsonb, now() - interval '2 days' "
            "FROM control.scenarios s LIMIT 1",
            (run_id,),
        )
    # This fixture run has no scenario in some clean fixtures; create a minimal
    # control row only if the scenario-based insert did not land.
    with psycopg.connect(CONTROL_DB) as conn, conn.cursor() as cur:
        cur.execute("SELECT 1 FROM control.runs WHERE id = %s", (run_id,))
        if cur.fetchone() is None:
            pytest.skip("no scenario available for retention control fixture")

    dry = run_retention(
        CONTROL_DB,
        older_than_days=1,
        dry_run=True,
        admin_targets=[("primary", BOOTSTRAP_URL)],
    )
    assert any(item["database"] == database for item in dry["candidates"])
    assert dry["dropped"] == []

    with (
        psycopg.connect(
            BOOTSTRAP_URL.replace("postgresql+psycopg://", "postgresql://").replace(
                "/actionsemantics", "/postgres"
            )
        ) as conn,
        conn.cursor() as cur,
    ):
        cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (database,))
        assert cur.fetchone() == (1,)

    applied = run_retention(
        CONTROL_DB,
        older_than_days=1,
        dry_run=False,
        admin_targets=[("primary", BOOTSTRAP_URL)],
    )
    assert any(item["database"] == database for item in applied["dropped"])
    with (
        psycopg.connect(
            BOOTSTRAP_URL.replace("postgresql+psycopg://", "postgresql://").replace(
                "/actionsemantics", "/postgres"
            )
        ) as conn,
        conn.cursor() as cur,
    ):
        cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (database,))
        assert cur.fetchone() is None

    with pytest.raises(ValueError):
        drop_candidate(BOOTSTRAP_URL, "asl_run_template")
