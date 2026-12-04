"""Fire-idempotency tests for control.fault_executions."""

from __future__ import annotations

import os
from typing import Any

import psycopg
import pytest

from services.worker.store import RunStore

pytestmark = pytest.mark.integration

CONTROL_URL = (
    "postgresql://asl_control_login:local-control-only-change-me@"
    f"{os.environ.get('ASL_PG_HOST', '127.0.0.1')}:{os.environ.get('ASL_PG_PORT', '55432')}"
    "/actionsemantics"
)

FAULT = {
    "fault_id": "FC-LEDGER-1",
    "fault_type": "drop_before_forward",
    "injection_layer": "PROXY",
    "route": "proxy",
    "trigger": "proxy.request.received",
    "max_fires": 1,
}


def _rows(run_id: str) -> list[tuple[str, str, int, Any, Any, dict[str, Any]]]:
    with psycopg.connect(CONTROL_URL) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT fault_id, status, seed, fired_at, completed_at, outcome_json "
            "FROM control.fault_executions WHERE run_id = %s ORDER BY fault_id",
            (run_id,),
        )
        rows = cur.fetchall()
    return [
        (str(row[0]), str(row[1]), int(row[2]), row[3], row[4], dict(row[5]))
        for row in rows
    ]


def test_schedule_and_claim_are_idempotent() -> None:
    store = RunStore(CONTROL_URL)
    run = store.create_fixture_run()

    assert store.schedule_fault_executions(run["run_id"], [FAULT], seed=42) == ["FC-LEDGER-1"]
    assert store.schedule_fault_executions(run["run_id"], [FAULT], seed=42) == []

    first = store.claim_fault_execution(
        run["run_id"],
        fault_id="FC-LEDGER-1",
        injection_layer="PROXY",
        fault_type="drop_before_forward",
        trigger="proxy.request.received",
        attempt_no=None,
        trigger_observed=True,
        route="proxy",
    )
    second = store.claim_fault_execution(
        run["run_id"],
        fault_id="FC-LEDGER-1",
        injection_layer="PROXY",
        fault_type="drop_before_forward",
        trigger="proxy.request.received",
        attempt_no=None,
        trigger_observed=True,
        route="proxy",
    )
    assert first is True
    assert second is False

    store.complete_fault_execution(
        run["run_id"], "FC-LEDGER-1", outcome={"result": "skipped_mcp_call"}
    )
    rows = _rows(run["run_id"])
    assert len(rows) == 1
    fault_id, status, seed, fired_at, completed_at, outcome = rows[0]
    assert fault_id == "FC-LEDGER-1"
    assert status == "COMPLETED"
    assert seed == 42
    assert fired_at is not None
    assert completed_at is not None
    assert outcome["route"] == "proxy"
    assert outcome["trigger_observed"] is True
    assert outcome["result"] == "skipped_mcp_call"


def test_skipped_trigger_cannot_fire_later() -> None:
    store = RunStore(CONTROL_URL)
    run = store.create_fixture_run()
    fault = {**FAULT, "fault_id": "FC-LEDGER-SKIP"}

    store.schedule_fault_executions(run["run_id"], [fault], seed=7)
    store.skip_fault_execution(
        run["run_id"],
        "FC-LEDGER-SKIP",
        outcome={"trigger_observed": False, "reason": "not observed"},
    )
    claimed = store.claim_fault_execution(
        run["run_id"],
        fault_id="FC-LEDGER-SKIP",
        injection_layer="PROXY",
        fault_type="drop_before_forward",
        trigger="proxy.request.received",
        attempt_no=None,
        trigger_observed=True,
    )

    assert claimed is False
    fault_id, status, _, _, _, outcome = _rows(run["run_id"])[0]
    assert fault_id == "FC-LEDGER-SKIP"
    assert status == "SKIPPED"
    assert outcome["trigger_observed"] is False


def test_scheduled_event_is_appended_once() -> None:
    store = RunStore(CONTROL_URL)
    run = store.create_fixture_run()

    store.schedule_fault_executions(run["run_id"], [FAULT], seed=42)
    store.schedule_fault_executions(run["run_id"], [FAULT], seed=42)

    with psycopg.connect(CONTROL_URL) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT count(*) FROM control.run_events "
            "WHERE run_id = %s AND event_type = 'proxy.fault.scheduled'",
            (run["run_id"],),
        )
        row = cur.fetchone()
    assert row is not None
    assert row[0] == 1
