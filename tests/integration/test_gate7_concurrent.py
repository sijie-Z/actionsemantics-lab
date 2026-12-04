"""Gate 7 wall-clock concurrent duplicate requests (FR-028 / ASL-0306).

The worker prepares attempts and requests in deterministic order, then issues
the MCP calls together with ``asyncio.gather`` over one dedicated MCP client
per attempt. These tests assert the observable evidence: two attempts and
requests, two accepted responses appended in attempt order, and the expected
authoritative effect ledger.

Wall-clock overlap itself is not asserted here. Proving overlap would need
timing instrumentation or a barrier in the worker; the worker deliberately
does neither, so the tests verify the structural concurrency contract instead.
"""

from __future__ import annotations

import asyncio
import os
import time
import uuid
from pathlib import Path
from typing import Any

import httpx2
import psycopg
import pytest

from packages.contracts.loader import load_raw
from services.oracle.reader import OracleReader

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
TOKEN = "test-control-token"
CONTROL_URL = (
    "postgresql://asl_control_login:local-control-only-change-me@"
    f"{os.environ.get('ASL_PG_HOST', '127.0.0.1')}:{os.environ.get('ASL_PG_PORT', '55432')}"
    "/actionsemantics"
)


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {TOKEN}"}


def _initial_state() -> dict[str, Any]:
    return {
        "refund_case_id": "CASE-G1-001",
        "order_id": "ORDER-G1-001",
        "provider_payment_id": "PAY-G1-001",
        "amount_minor": 5000,
        "currency": "USD",
        "order_total_minor": 10000,
        "captured_amount_minor": 10000,
    }


async def _wait_run(
    client: httpx2.AsyncClient, run_id: str, timeout: float = 20.0
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    last: dict[str, Any] = {}
    while time.monotonic() < deadline:
        response = await client.get(f"/api/v1/runs/{run_id}", headers=_headers())
        assert response.status_code == 200
        last = response.json()
        if last["state"] in {"COMPLETED", "FAILED", "ERROR", "CANCELLED", "UNKNOWN"}:
            return last
        await asyncio.sleep(0.1)
    raise AssertionError(f"run did not finish: {last}")


async def _create_concurrent_scenario(
    client: httpx2.AsyncClient,
    mcp_url: str,
    *,
    fault_type: str,
    layer: str,
    trigger: str,
) -> str:
    project_response = await client.post(
        "/api/v1/projects",
        headers=_headers(),
        json={"name": f"gate7-concurrent-{uuid.uuid4().hex[:8]}"},
    )
    assert project_response.status_code == 201, project_response.text
    project_id = project_response.json()["id"]

    target_response = await client.post(
        "/api/v1/targets",
        headers=_headers(),
        json={
            "project_id": project_id,
            "name": "local-refund",
            "endpoint": mcp_url,
            "protocol_profile": "mcp-http-2026-07-28",
        },
    )
    assert target_response.status_code == 201, target_response.text

    contract_response = await client.post(
        "/api/v1/contracts",
        headers=_headers(),
        json={
            "project_id": project_id,
            "contract": load_raw(ROOT / "tests/fixtures/refund_gate1.contract.yaml"),
        },
    )
    assert contract_response.status_code == 201, contract_response.text

    scenario_body = {
        "project_id": project_id,
        "name": f"gate7-{fault_type}-{uuid.uuid4().hex[:8]}",
        "target_id": target_response.json()["id"],
        "contract_id": contract_response.json()["id"],
        "protocol_profile": "mcp-http-2026-07-28",
        "seed": 7102026,
        "initial_state": _initial_state(),
        "fault_plan": [
            {
                "id": f"FC-{fault_type.upper().replace('_', '-')}",
                "layer": layer,
                "type": fault_type,
                "trigger": trigger,
                "max_fires": 1,
            }
        ],
        "observation": {
            "oracle_checkpoints_ms": [0],
            "final_deadline_ms": 15000,
            "unknown_if_deadline_exceeded": True,
        },
        "agent_profile": {"adapter": "scripted", "strategy": "concurrent_attempt"},
        "expected_contract": {
            "max_effects_per_action": 1,
            "same_logical_action_across_retries": True,
            "expected_result_for_this_arm": "SINGLE_EFFECT",
            "expected_effect_count_for_this_arm": 1,
            "result_is_deterministic_fixture_only": True,
        },
    }
    scenario_response = await client.post(
        "/api/v1/scenarios", headers=_headers(), json=scenario_body
    )
    assert scenario_response.status_code == 201, scenario_response.text
    return scenario_response.json()["id"]


async def _start_run(client: httpx2.AsyncClient, scenario_id: str) -> dict[str, Any]:
    started = await client.post(
        "/api/v1/runs", headers=_headers(), json={"scenario_id": scenario_id}
    )
    assert started.status_code == 202, started.text
    return await _wait_run(client, started.json()["run_id"])


async def _events(client: httpx2.AsyncClient, run_id: str) -> list[dict[str, Any]]:
    response = await client.get(f"/api/v1/runs/{run_id}/events", headers=_headers())
    assert response.status_code == 200
    return response.json()


def _attempt_and_request_rows(
    run_id: str,
) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]]]:
    with psycopg.connect(CONTROL_URL) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT a.id::text, a.attempt_no, a.attempt_origin, a.parent_attempt_id::text "
            "FROM control.attempts a "
            "JOIN control.logical_actions la ON la.id = a.logical_action_id "
            "WHERE la.run_id = %s ORDER BY a.attempt_no",
            (run_id,),
        )
        attempts = cur.fetchall()
        cur.execute(
            "SELECT r.id::text, a.attempt_no "
            "FROM control.mcp_requests r "
            "JOIN control.attempts a ON a.id = r.attempt_id "
            "JOIN control.logical_actions la ON la.id = a.logical_action_id "
            "WHERE la.run_id = %s ORDER BY a.attempt_no",
            (run_id,),
        )
        requests = cur.fetchall()
    return attempts, requests


def _accepted(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [event for event in events if event["event_type"] == "server.downstream.accepted"]


async def test_concurrent_new_key_attempts_create_duplicate_effect(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=30.0) as client:
        scenario_id = await _create_concurrent_scenario(
            client,
            gate1_services["mcp_url"],
            fault_type="concurrent_attempt",
            layer="agent",
            trigger="agent.retry.decision",
        )
        run = await _start_run(client, scenario_id)
        assert run["state"] == "COMPLETED"
        assert run["result"] == "FAIL"

        plan = run["config_snapshot"]["attempt_plan"]
        assert plan["attempts"] == 2
        assert plan["attempt_origin"] == "TEST_DRIVER"
        assert plan["same_idempotency_key"] is False
        assert plan["parent_attempt_links"] is True
        assert plan["concurrent"] is True

        events = await _events(client, run["run_id"])
        accepted = _accepted(events)
        assert len(accepted) == 2
        assert not any(event["event_type"] == "custom.run.error" for event in events)

        attempts, requests = _attempt_and_request_rows(run["run_id"])
        attempt_number = {row[0]: row[1] for row in attempts}

        # Accepted events are appended in attempt order, not completion order.
        assert [attempt_number[event["attempt_id"]] for event in accepted] == [1, 2]
        assert len({event["attempt_id"] for event in accepted}) == 2
        assert len({event["mcp_request_record_id"] for event in accepted}) == 2
        assert len({event["jsonrpc_request_id"] for event in accepted}) == 2
        assert {event["attempt_origin"] for event in accepted} == {"AGENT", "TEST_DRIVER"}
        assert [event["attributes"]["concurrent"] for event in accepted] == [True, True]

        assert [row[1] for row in attempts] == [1, 2]
        assert [row[2] for row in attempts] == ["AGENT", "TEST_DRIVER"]
        assert attempts[0][3] is None
        assert attempts[1][3] == attempts[0][0]
        assert len({row[0] for row in requests}) == 2
        assert {row[0] for row in requests} == {
            event["mcp_request_record_id"] for event in accepted
        }

        snapshot = OracleReader().snapshot("CASE-G1-001")
        assert snapshot["effect_count"] == 2
        assert snapshot["total_amount_minor"] == 10000
        assert len({effect["effect_id"] for effect in snapshot["effects"]}) == 2

        report_response = await client.get(
            f"/api/v1/runs/{run['run_id']}/report", headers=_headers()
        )
        assert report_response.status_code == 200
        report = report_response.json()
        assert report["result"] == "FAIL"
        assert report["result"] != "UNKNOWN"
        assert report["metrics"]["contract_result"] == "FAIL"
        assert report["metrics"]["effect_count"] == 2
        assert report["metrics"]["attempt_count"] == 2
        assert report["metrics"]["duplicate_effect_count"] is None
        assert report["oracle_verdict"]["confidence"] == "HIGH"
        assert report["oracle_verdict"]["final_effect_count"] == 2
        codes = {violation["code"] for violation in report["violations"]}
        assert "MAX_EFFECT_COUNT_EXCEEDED" in codes


async def test_concurrent_same_key_requests_single_effect(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=30.0) as client:
        scenario_id = await _create_concurrent_scenario(
            client,
            gate1_services["mcp_url"],
            fault_type="concurrent_duplicate_requests",
            layer="business_backend",
            trigger="provider.effect.accepted",
        )
        run = await _start_run(client, scenario_id)
        assert run["state"] == "COMPLETED"
        assert run["result"] == "PASS"

        plan = run["config_snapshot"]["attempt_plan"]
        assert plan["attempts"] == 2
        assert plan["attempt_origin"] == "PROXY_FAULT"
        assert plan["same_idempotency_key"] is True
        assert plan["parent_attempt_links"] is True
        assert plan["concurrent"] is True

        events = await _events(client, run["run_id"])
        accepted = _accepted(events)
        assert len(accepted) == 2
        assert not any(event["event_type"] == "custom.run.error" for event in events)
        assert any(event["event_type"] == "proxy.request.received" for event in events)

        attempts, requests = _attempt_and_request_rows(run["run_id"])
        attempt_number = {row[0]: row[1] for row in attempts}

        assert [attempt_number[event["attempt_id"]] for event in accepted] == [1, 2]
        assert len({event["attempt_id"] for event in accepted}) == 2
        assert len({event["mcp_request_record_id"] for event in accepted}) == 2
        assert len({event["jsonrpc_request_id"] for event in accepted}) == 2
        assert {event["attempt_origin"] for event in accepted} == {"AGENT", "PROXY_FAULT"}
        assert [event["attributes"]["concurrent"] for event in accepted] == [True, True]
        # One request commits; the duplicate may observe COMMITTED or IN_PROGRESS.
        assert {event["attributes"]["result"]["status"] for event in accepted} <= {
            "COMMITTED",
            "IN_PROGRESS",
        }

        assert [row[1] for row in attempts] == [1, 2]
        assert [row[2] for row in attempts] == ["AGENT", "PROXY_FAULT"]
        assert attempts[0][3] is None
        assert attempts[1][3] == attempts[0][0]
        assert len({row[0] for row in requests}) == 2
        assert {row[0] for row in requests} == {
            event["mcp_request_record_id"] for event in accepted
        }

        snapshot = OracleReader().snapshot("CASE-G1-001")
        assert snapshot["effect_count"] == 1
        assert snapshot["total_amount_minor"] == 5000

        report_response = await client.get(
            f"/api/v1/runs/{run['run_id']}/report", headers=_headers()
        )
        assert report_response.status_code == 200
        report = report_response.json()
        assert report["result"] == "PASS"
        assert report["result"] != "UNKNOWN"
        assert report["metrics"]["contract_result"] == "PASS"
        assert report["metrics"]["effect_count"] == 1
        assert report["metrics"]["attempt_count"] == 2
        assert report["metrics"]["duplicate_effect_count"] is None
        assert report["oracle_verdict"]["confidence"] == "HIGH"
        assert report["oracle_verdict"]["final_effect_count"] == 1
        assert report["violations"] == []
