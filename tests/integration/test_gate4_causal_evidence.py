"""Gate 4 causal evidence: six ID layers, retry grouping, edge labels, report.

The worker run is real: real MCP server, real Payment Simulator write, real
run-scoped Oracle read. Every asserted identifier is read back from PostgreSQL
or from the Oracle ledger, not from the worker's return value alone.
"""

from __future__ import annotations

import asyncio
import os
from typing import Any

import psycopg
import pytest

from services.worker.runner import execute_scripted_refund
from services.worker.store import RunStore

pytestmark = pytest.mark.integration

HOST = os.environ.get("ASL_PG_HOST", "127.0.0.1")
PORT = os.environ.get("ASL_PG_PORT", "55432")
CONTROL_URL = os.environ.get(
    "DATABASE_URL",
    f"postgresql+psycopg://asl_control_login:local-control-only-change-me@{HOST}:{PORT}/actionsemantics",
).replace("postgresql+psycopg://", "postgresql://")
ORACLE_URL = os.environ.get(
    "ORACLE_DATABASE_URL",
    f"postgresql+psycopg://asl_oracle_login:local-oracle-only-change-me@{HOST}:{PORT}/actionsemantics",
).replace("postgresql+psycopg://", "postgresql://")

LINK_METHODS = {"EXPLICIT", "CONTRACT", "HEURISTIC", "UNKNOWN"}
CONFIDENCES = {"HIGH", "MEDIUM", "LOW", "UNKNOWN"}


def test_six_ids_retry_grouping_and_edge_labels(gate1_services: dict[str, Any]) -> None:
    store = RunStore(CONTROL_URL)
    ids = store.create_fixture_run()
    run_id = ids["run_id"]
    result = asyncio.run(
        execute_scripted_refund(
            store,
            run_id=run_id,
            mcp_url=gate1_services["mcp_url"],
            initial_state={
                "refund_case_id": "CASE-G1-001",
                "order_id": "ORDER-G1-001",
                "provider_payment_id": "PAY-G1-001",
                "amount_minor": 5000,
                "currency": "USD",
            },
            idempotency_key="gate4-six-ids",
            attempts=2,
            attempt_origin="TEST_DRIVER",
            same_idempotency_key=True,
        )
    )
    assert result["result"] == "PASS"
    action_id = result["logical_action_id"]
    effect_id = result["effect_id"]
    assert effect_id is not None

    with psycopg.connect(CONTROL_URL, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute("SELECT state, result FROM control.runs WHERE id = %s", (run_id,))
        assert cur.fetchone() == ("COMPLETED", "PASS")

        cur.execute(
            "SELECT id, operation, status FROM control.logical_actions WHERE run_id = %s",
            (run_id,),
        )
        actions = cur.fetchall()
        assert len(actions) == 1
        assert actions[0][0] == action_id
        assert actions[0][1] == "refund"

        cur.execute(
            "SELECT id, attempt_no, attempt_origin, parent_attempt_id "
            "FROM control.attempts WHERE logical_action_id = %s ORDER BY attempt_no",
            (action_id,),
        )
        attempts = cur.fetchall()
        assert [row[1] for row in attempts] == [1, 2]
        assert [row[2] for row in attempts] == ["AGENT", "TEST_DRIVER"]
        assert attempts[0][3] is None
        assert str(attempts[1][3]) == str(attempts[0][0])
        attempt_ids = {str(row[0]) for row in attempts}

        cur.execute(
            "SELECT r.id, r.attempt_id, r.jsonrpc_request_id, a.attempt_no "
            "FROM control.mcp_requests r "
            "JOIN control.attempts a ON a.id = r.attempt_id "
            "WHERE a.logical_action_id = %s ORDER BY a.attempt_no",
            (action_id,),
        )
        requests = cur.fetchall()
        assert [row[3] for row in requests] == [1, 2]
        assert len({row[1] for row in requests}) == 2
        assert {str(row[1]) for row in requests} == attempt_ids
        jsonrpc_ids = {str(row[2]) for row in requests}
        assert len(jsonrpc_ids) == 2
        request_ids = {str(row[0]) for row in requests}

        cur.execute(
            "SELECT se.id, se.mcp_request_record_id "
            "FROM control.server_executions se "
            "JOIN control.mcp_requests r ON r.id = se.mcp_request_record_id "
            "JOIN control.attempts a ON a.id = r.attempt_id "
            "WHERE a.logical_action_id = %s "
            "ORDER BY se.phase_started_at, se.id",
            (action_id,),
        )
        executions = cur.fetchall()
        execution_ids = {str(row[0]) for row in executions}
        assert len(executions) == 2
        assert {str(row[1]) for row in executions} == request_ids

        cur.execute(
            "SELECT sequence_no, event_type, link_method, confidence, logical_action_id, "
            "attempt_id, mcp_request_record_id, server_execution_id, effect_id, "
            "jsonrpc_request_id FROM control.run_events WHERE run_id = %s "
            "ORDER BY sequence_no",
            (run_id,),
        )
        events = cur.fetchall()

    assert [row[0] for row in events] == list(range(1, len(events) + 1))
    assert events
    assert all(row[2] in LINK_METHODS for row in events)
    assert all(row[3] in CONFIDENCES for row in events)

    provider_events = [row for row in events if row[1] == "provider.effect.committed"]
    assert len(provider_events) == 1
    provider_event = provider_events[0]
    assert provider_event[2] == "CONTRACT"
    assert provider_event[3] == "HIGH"
    assert provider_event[4] == action_id
    assert str(provider_event[8]) == effect_id
    assert str(provider_event[5]) in attempt_ids
    assert str(provider_event[6]) in request_ids
    assert str(provider_event[9]) in jsonrpc_ids

    execution_events = [row for row in events if row[1] == "server.execution.accepted"]
    assert len(execution_events) == 2
    for event in execution_events:
        assert event[2] == "EXPLICIT"
        assert event[3] == "HIGH"
        assert event[4] == action_id
        assert str(event[5]) in attempt_ids
        assert str(event[6]) in request_ids
        assert str(event[7]) in execution_ids
        assert str(event[9]) in jsonrpc_ids

    with psycopg.connect(ORACLE_URL) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT run_id FROM provider.refund_effects WHERE effect_id = %s",
            (effect_id,),
        )
        ledger_row = cur.fetchone()
    assert ledger_row is not None
    assert str(ledger_row[0]) == run_id
