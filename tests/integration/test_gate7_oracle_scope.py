"""FR-041/FR-044: Oracle adapter scope is explicit and mismatch is UNKNOWN."""

from __future__ import annotations

import asyncio
import os
from typing import Any

import psycopg
import pytest

from services.oracle.reader import OracleReader
from services.worker.runner import run_scripted_refund
from services.worker.store import RunStore

pytestmark = pytest.mark.integration

CONTROL_URL = (
    "postgresql://asl_control_login:local-control-only-change-me@"
    f"{os.environ.get('ASL_PG_HOST', '127.0.0.1')}:{os.environ.get('ASL_PG_PORT', '55432')}"
    "/actionsemantics"
)


def test_postgres_oracle_scope_and_mismatch(gate1_services: dict[str, Any]) -> None:
    reader = OracleReader()
    scoped = reader.snapshot(
        "CASE-G1-001",
        run_id="run-scope-1",
        order_id="ORDER-G1-001",
    )
    assert scoped["run_id"] == "run-scope-1"
    assert scoped["order_id"] == "ORDER-G1-001"
    assert scoped["scope"] == {
        "refund_case_id": "CASE-G1-001",
        "run_id": "run-scope-1",
        "order_id": "ORDER-G1-001",
    }

    mismatch = reader.snapshot(
        "CASE-G1-001",
        run_id="run-scope-1",
        order_id="ORDER-NOT-THIS-CASE",
    )
    assert mismatch["outcome"] == "UNKNOWN"
    assert mismatch["confidence"] == "UNKNOWN"
    assert mismatch["effect_count"] == 0
    assert mismatch["error_code"] == "ORACLE_SCOPE_MISMATCH"
    assert mismatch["order_id"] == "ORDER-NOT-THIS-CASE"


def test_worker_snapshots_carry_run_and_order_scope(gate1_services: dict[str, Any]) -> None:
    store = RunStore(CONTROL_URL)
    result = asyncio.run(
        run_scripted_refund(
            gate1_services["mcp_url"],
            store,
            refund_case_id="CASE-G1-001",
            order_id="ORDER-G1-001",
            provider_payment_id="PAY-G1-001",
            idempotency_key="oracle-scope-integration-key",
        )
    )
    assert result["baseline"]["run_id"] == result["run_id"]
    assert result["baseline"]["order_id"] == "ORDER-G1-001"
    assert result["final"]["run_id"] == result["run_id"]
    assert result["final"]["order_id"] == "ORDER-G1-001"

    with psycopg.connect(CONTROL_URL) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT checkpoint, snapshot_json->>'run_id', snapshot_json->>'order_id' "
            "FROM control.oracle_snapshots WHERE run_id = %s ORDER BY checkpoint",
            (result["run_id"],),
        )
        rows = cur.fetchall()
    assert [(row[0], row[1], row[2]) for row in rows] == [
        ("baseline", result["run_id"], "ORDER-G1-001"),
        ("final", result["run_id"], "ORDER-G1-001"),
    ]
