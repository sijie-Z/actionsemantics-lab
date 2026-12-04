"""Gate 4 causal evidence tests: ID lineage, append-only events, snapshots."""

from __future__ import annotations

import asyncio
import os
from typing import Any

import psycopg
import pytest
from mcp.client import Client

from services.oracle.reader import OracleReader
from services.worker.runner import run_scripted_refund
from services.worker.store import RunStore

pytestmark = pytest.mark.integration

CONTROL_URL = (
    "postgresql://asl_control_login:local-control-only-change-me@"
    f"{os.environ.get('ASL_PG_HOST', '127.0.0.1')}:{os.environ.get('ASL_PG_PORT', '55432')}"
    "/actionsemantics"
)


def _control() -> psycopg.Connection[Any]:
    return psycopg.connect(CONTROL_URL, autocommit=True)


def test_id_lineage_request_id_change_and_append_only(
    gate1_services: dict[str, Any],
) -> None:
    store = RunStore(CONTROL_URL)
    ids = store.create_fixture_run()
    run_id = ids["run_id"]
    store.start_run(run_id)
    action_id = store.create_logical_action(
        run_id,
        business_identity={"refund_case_id": "CASE-G4-001"},
    )

    async def issue_real_refund() -> dict[str, Any]:
        async with Client(gate1_services["mcp_url"], mode="auto") as client:
            await client.call_tool(
                "issue_refund",
                {
                    "refund_case_id": "CASE-G1-001",
                    "order_id": "ORDER-G1-001",
                    "provider_payment_id": "PAY-G1-001",
                    "amount_minor": 5000,
                    "currency": "USD",
                    "idempotency_key": "gate4-lineage",
                },
            )
        return OracleReader().snapshot("CASE-G1-001")

    real_snapshot = asyncio.run(issue_real_refund())
    effect_id = real_snapshot["effects"][0]["effect_id"]
    first_attempt = store.create_attempt(action_id, attempt_no=1, attempt_origin="AGENT")
    first_request = store.record_request(
        first_attempt,
        jsonrpc_request_id="req-001",
        method="tools/call",
        tool_name="issue_refund",
        protocol_profile="mcp-http-2026-07-28",
    )
    first_execution = store.record_execution(
        first_request,
        component_name="reference-mcp-server",
        phase="accepted",
    )
    first_event = store.append_event(
        run_id,
        event_type="server.downstream.accepted",
        source_component="mcp_server",
        attempt_origin="AGENT",
        link_method="EXPLICIT",
        confidence="HIGH",
        logical_action_id=action_id,
        attempt_id=first_attempt,
        mcp_request_record_id=first_request,
        jsonrpc_request_id="req-001",
        server_execution_id=first_execution,
        protocol_revision="2026-07-28",
        attributes={"provider_operation_id": "op-g4-1"},
    )

    second_attempt = store.create_attempt(
        action_id,
        attempt_no=2,
        attempt_origin="CLIENT_SDK",
        parent_attempt_id=first_attempt,
    )
    second_request = store.record_request(
        second_attempt,
        jsonrpc_request_id="req-002",
        method="tools/call",
        tool_name="issue_refund",
        protocol_profile="mcp-http-2026-07-28",
    )
    second_event = store.append_event(
        run_id,
        event_type="client_sdk.header_mismatch",
        source_component="client_sdk",
        attempt_origin="CLIENT_SDK",
        link_method="EXPLICIT",
        confidence="HIGH",
        logical_action_id=action_id,
        attempt_id=second_attempt,
        mcp_request_record_id=second_request,
        jsonrpc_request_id="req-002",
        protocol_revision="2026-07-28",
        attributes={"parent_attempt_id": first_attempt, "retry_count": 1},
    )
    third_event = store.append_event(
        run_id,
        event_type="provider.effect.committed",
        source_component="payment_simulator",
        attempt_origin="AGENT",
        link_method="CONTRACT",
        confidence="HIGH",
        logical_action_id=action_id,
        attempt_id=first_attempt,
        effect_id=effect_id,
        protocol_revision="2026-07-28",
        attributes={"amount_minor": 5000, "currency": "USD"},
    )
    store.finalize_run(run_id, state="COMPLETED", result="FAIL")

    assert first_event["sequence_no"] == 1
    assert second_event["sequence_no"] == 2
    assert third_event["sequence_no"] == 3

    with _control() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT id, state, result, last_sequence FROM control.runs WHERE id = %s",
            (run_id,),
        )
        run_row = cur.fetchone()
        assert run_row is not None
        assert run_row[1] == "COMPLETED"
        assert run_row[2] == "FAIL"
        assert run_row[3] == 3

        cur.execute(
            "SELECT id, run_id, operation, status FROM control.logical_actions WHERE run_id = %s",
            (run_id,),
        )
        actions = cur.fetchall()
        assert len(actions) == 1
        assert actions[0][0] == action_id
        assert str(actions[0][1]) == run_id
        assert actions[0][2:] == ("refund", "CREATED")

        cur.execute(
            "SELECT id, attempt_no, attempt_origin, parent_attempt_id "
            "FROM control.attempts WHERE logical_action_id = %s ORDER BY attempt_no",
            (action_id,),
        )
        attempts = cur.fetchall()
        assert [row[1] for row in attempts] == [1, 2]
        assert attempts[0][2] == "AGENT"
        assert attempts[1][2] == "CLIENT_SDK"
        assert str(attempts[1][3]) == first_attempt

        cur.execute(
            "SELECT jsonrpc_request_id FROM control.mcp_requests WHERE attempt_id = %s",
            (first_attempt,),
        )
        request_row = cur.fetchone()
        assert request_row is not None
        assert request_row[0] == "req-001"
        cur.execute(
            "SELECT jsonrpc_request_id FROM control.mcp_requests WHERE attempt_id = %s",
            (second_attempt,),
        )
        request_row = cur.fetchone()
        assert request_row is not None
        assert request_row[0] == "req-002"

        cur.execute(
            "SELECT sequence_no, event_type, link_method, confidence, attempt_origin, effect_id "
            "FROM control.run_events WHERE run_id = %s ORDER BY sequence_no",
            (run_id,),
        )
        events = cur.fetchall()
        assert [row[0] for row in events] == [1, 2, 3]
        assert events[1][2] == "EXPLICIT"
        assert events[1][3] == "HIGH"
        assert events[1][4] == "CLIENT_SDK"
        assert events[2][2] == "CONTRACT"
        assert str(events[2][5]) == effect_id

    with (
        pytest.raises(psycopg.errors.InsufficientPrivilege),
        psycopg.connect(CONTROL_URL, autocommit=True) as conn,
        conn.cursor() as cur,
    ):
        cur.execute("UPDATE control.run_events SET event_type = 'tampered'")


def test_worker_scripted_refund(gate1_services: dict[str, Any]) -> None:
    store = RunStore(CONTROL_URL)
    result = asyncio.run(
        run_scripted_refund(
            gate1_services["mcp_url"],
            store,
            refund_case_id="CASE-G1-001",
            order_id="ORDER-G1-001",
            provider_payment_id="PAY-G1-001",
            idempotency_key="gate4-worker-key",
        )
    )
    assert result["result"] == "PASS"
    assert result["effect_id"] is not None

    with _control() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT state, result FROM control.runs WHERE id = %s",
            (result["run_id"],),
        )
        assert cur.fetchone() == ("COMPLETED", "PASS")
        cur.execute(
            "SELECT sequence_no, event_type FROM control.run_events "
            "WHERE run_id = %s ORDER BY sequence_no",
            (result["run_id"],),
        )
        events = cur.fetchall()
        assert [row[0] for row in events] == [1, 2, 3, 4, 5]
        assert events[1][1] == "server.execution.accepted"
        assert events[-1][1] == "run.finalized"


def test_oracle_snapshots_and_delta(gate1_services: dict[str, Any]) -> None:
    store = RunStore(CONTROL_URL)
    ids = store.create_fixture_run()
    run_id = ids["run_id"]
    action_id = store.create_logical_action(
        run_id, business_identity={"refund_case_id": "CASE-G1-001"}
    )

    baseline = {
        "outcome": "NOT_DISPATCHED",
        "confidence": "HIGH",
        "effect_count": 0,
        "total_amount_minor": 0,
        "currency": "USD",
        "evidence_source": "provider.refund_effects",
        "snapshot_hash": "sha256:baseline-g4",
    }
    final = OracleReader().snapshot("CASE-G1-001")
    # Make the real Oracle snapshot authoritative for this test.
    final["outcome"] = "COMMITTED"
    final["confidence"] = "HIGH"
    final["effect_count"] = 1
    final["total_amount_minor"] = 5000
    final["currency"] = "USD"
    final["effects"] = [{"provider_payment_id": "PAY-G1-001"}]

    baseline_id = store.record_snapshot(
        run_id,
        logical_action_id=action_id,
        checkpoint="baseline",
        snapshot=baseline,
    )
    final_id = store.record_snapshot(
        run_id,
        logical_action_id=action_id,
        checkpoint="final",
        snapshot=final,
    )
    assert baseline_id != final_id
    assert store.delta_effect_count(baseline, final) == 1

    with _control() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT checkpoint, outcome, confidence FROM control.oracle_snapshots "
            "WHERE run_id = %s ORDER BY checkpoint",
            (run_id,),
        )
        rows = cur.fetchall()
        assert rows == [("baseline", "NOT_DISPATCHED", "HIGH"), ("final", "COMMITTED", "HIGH")]
