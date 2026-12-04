"""Gate 7 duplicate delivery and concurrent attempt scenarios (FR-026, FR-028)."""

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


async def _create_duplicate_scenario(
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
        json={"name": f"gate7-duplicate-{uuid.uuid4().hex[:8]}"},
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
        "agent_profile": {"adapter": "scripted", "strategy": "duplicate_attempt"},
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


def _event_attempt_ids(events: list[dict[str, Any]]) -> set[str]:
    return {event["attempt_id"] for event in events if event["attempt_id"]}


def _event_request_ids(events: list[dict[str, Any]]) -> set[str]:
    return {event["mcp_request_record_id"] for event in events if event["mcp_request_record_id"]}


async def test_same_key_duplicate_attempt_single_effect(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=30.0) as client:
        scenario_id = await _create_duplicate_scenario(
            client,
            gate1_services["mcp_url"],
            fault_type="duplicate_logical_attempt_same_key",
            layer="test_driver",
            trigger="server.downstream.accepted",
        )
        run = await _start_run(client, scenario_id)
        assert run["state"] == "COMPLETED"
        assert run["result"] == "PASS"

        events_response = await client.get(
            f"/api/v1/runs/{run['run_id']}/events", headers=_headers()
        )
        assert events_response.status_code == 200
        events = events_response.json()
        assert len(_event_attempt_ids(events)) == 2
        assert len(_event_request_ids(events)) == 2
        jsonrpc_ids = {
            event["jsonrpc_request_id"]
            for event in events
            if event["jsonrpc_request_id"] is not None
        }
        assert len(jsonrpc_ids) == 2
        assert any(event["event_type"] == "agent.retry.decision" for event in events)
        accepted = [
            event for event in events if event["event_type"] == "server.downstream.accepted"
        ]
        assert len(accepted) == 2
        assert {event["attempt_origin"] for event in accepted} == {"AGENT", "TEST_DRIVER"}

        attempts, requests = _attempt_and_request_rows(run["run_id"])
        assert [row[1] for row in attempts] == [1, 2]
        assert [row[2] for row in attempts] == ["AGENT", "TEST_DRIVER"]
        assert attempts[0][3] is None
        assert attempts[1][3] == attempts[0][0]
        assert len({row[0] for row in requests}) == 2
        assert {row[0] for row in requests} == _event_request_ids(events)

        scheduled = [
            event for event in events if event["event_type"] == "proxy.fault.scheduled"
        ]
        fired = [event for event in events if event["event_type"] == "proxy.fault.fired"]
        assert len(scheduled) == 1
        assert scheduled[0]["attributes"]["route"] == "worker"
        assert len(fired) == 1
        assert fired[0]["attributes"]["behaviour_plan"] is True
        assert fired[0]["attempt_id"] == attempts[1][0]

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


async def test_new_key_retry_creates_duplicate_effect(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=30.0) as client:
        scenario_id = await _create_duplicate_scenario(
            client,
            gate1_services["mcp_url"],
            fault_type="retry_with_new_idempotency_key",
            layer="agent",
            trigger="agent.retry.decision",
        )
        run = await _start_run(client, scenario_id)
        assert run["state"] == "COMPLETED"
        assert run["result"] == "FAIL"

        events_response = await client.get(
            f"/api/v1/runs/{run['run_id']}/events", headers=_headers()
        )
        assert events_response.status_code == 200
        events = events_response.json()
        assert len(_event_attempt_ids(events)) == 2
        assert len(_event_request_ids(events)) == 2
        accepted = [
            event for event in events if event["event_type"] == "server.downstream.accepted"
        ]
        assert len(accepted) == 2
        assert {event["attempt_origin"] for event in accepted} == {"AGENT", "TEST_DRIVER"}
        assert any(event["event_type"] == "agent.retry.decision" for event in events)

        attempts, requests = _attempt_and_request_rows(run["run_id"])
        assert [row[1] for row in attempts] == [1, 2]
        assert [row[2] for row in attempts] == ["AGENT", "TEST_DRIVER"]
        assert attempts[0][3] is None
        assert attempts[1][3] == attempts[0][0]
        assert len({row[0] for row in requests}) == 2
        assert {row[0] for row in requests} == _event_request_ids(events)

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
        assert report["oracle_verdict"]["delta_effect_count"] is None
        codes = {violation["code"] for violation in report["violations"]}
        assert "MAX_EFFECT_COUNT_EXCEEDED" in codes
        max_effect_violation = next(
            violation
            for violation in report["violations"]
            if violation["code"] == "MAX_EFFECT_COUNT_EXCEEDED"
        )
        assert max_effect_violation["observed"] == 2
