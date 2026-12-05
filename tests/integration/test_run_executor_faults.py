"""Product-run execution of Scenario fault plans and observation windows.

These tests exercise the controlled subset that the worker can execute without
claiming a protocol-proxy path: a before-forward drop, a detached late commit
with read lag, a too-short observation deadline, and the real server execution
ID returned by the reference MCP server.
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
        await asyncio.sleep(0.05)
    raise AssertionError(f"run did not finish: {last}")


async def _create_scenario(
    client: httpx2.AsyncClient,
    mcp_url: str,
    *,
    fault_plan: list[dict[str, Any]],
    expected_effect_count: int,
    observation: dict[str, Any],
) -> str:
    project = await client.post(
        "/api/v1/projects",
        headers=_headers(),
        json={"name": f"executor-faults-{uuid.uuid4().hex[:8]}"},
    )
    assert project.status_code == 201, project.text
    project_id = project.json()["id"]

    target = await client.post(
        "/api/v1/targets",
        headers=_headers(),
        json={
            "project_id": project_id,
            "name": "local-refund",
            "endpoint": mcp_url,
            "protocol_profile": "mcp-http-2026-07-28",
        },
    )
    assert target.status_code == 201, target.text

    contract = await client.post(
        "/api/v1/contracts",
        headers=_headers(),
        json={
            "project_id": project_id,
            "contract": load_raw(ROOT / "tests/fixtures/refund_gate1.contract.yaml"),
        },
    )
    assert contract.status_code == 201, contract.text

    scenario = await client.post(
        "/api/v1/scenarios",
        headers=_headers(),
        json={
            "project_id": project_id,
            "name": f"executor-faults-{uuid.uuid4().hex[:8]}",
            "target_id": target.json()["id"],
            "contract_id": contract.json()["id"],
            "protocol_profile": "mcp-http-2026-07-28",
            "seed": 7102026,
            "initial_state": _initial_state(),
            "fault_plan": fault_plan,
            "observation": observation,
            "agent_profile": {"adapter": "scripted", "strategy": "single_attempt"},
            "expected_contract": {
                "max_effects_per_action": 1,
                "same_logical_action_across_retries": True,
                "expected_result_for_this_arm": (
                    "SINGLE_EFFECT" if expected_effect_count == 1 else "NO_EFFECT"
                ),
                "expected_effect_count_for_this_arm": expected_effect_count,
                "result_is_deterministic_fixture_only": True,
            },
        },
    )
    assert scenario.status_code == 201, scenario.text
    return scenario.json()["id"]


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


def _snapshot_rows(run_id: str) -> list[dict[str, Any]]:
    with psycopg.connect(CONTROL_URL) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT checkpoint, outcome, snapshot_json "
            "FROM control.oracle_snapshots WHERE run_id = %s "
            "ORDER BY observed_at, checkpoint",
            (run_id,),
        )
        rows = cur.fetchall()
    return [{"checkpoint": row[0], "outcome": row[1], "snapshot": row[2]} for row in rows]


def _fault_execution_rows(run_id: str) -> list[dict[str, Any]]:
    with psycopg.connect(CONTROL_URL) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT fault_id, fault_type, injection_layer, status, seed, "
            " fired_at, completed_at, outcome_json "
            "FROM control.fault_executions WHERE run_id = %s ORDER BY fault_id",
            (run_id,),
        )
        rows = cur.fetchall()
    return [
        {
            "fault_id": row[0],
            "fault_type": row[1],
            "injection_layer": row[2],
            "status": row[3],
            "seed": row[4],
            "fired_at": row[5],
            "completed_at": row[6],
            "outcome": row[7],
        }
        for row in rows
    ]


def _insert_terminal_run(scenario_id: str) -> str:
    """Create a terminal run row so replay validation can be exercised."""

    with psycopg.connect(CONTROL_URL) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT project_id, protocol_profile, seed FROM control.scenarios WHERE id = %s",
            (scenario_id,),
        )
        row = cur.fetchone()
        assert row is not None
        project_id, protocol_profile, seed = row
        cur.execute(
            "INSERT INTO control.runs "
            "(project_id, scenario_id, state, result, protocol_profile, "
            " agent_adapter, seed, started_at, finished_at) "
            "VALUES (%s, %s, 'COMPLETED', 'FAIL', %s, 'scripted', %s, now(), now()) "
            "RETURNING id",
            (project_id, scenario_id, protocol_profile, seed),
        )
        run_row = cur.fetchone()
        assert run_row is not None
        return str(run_row[0])


async def _wait_oracle_outcome(case_id: str, outcome: str, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if OracleReader().snapshot(case_id)["outcome"] == outcome:
            return True
        await asyncio.sleep(0.1)
    return OracleReader().snapshot(case_id)["outcome"] == outcome


DROP_FAULT = {
    "id": "SC-F-002",
    "layer": "proxy",
    "type": "drop_before_forward",
    "trigger": "proxy.request.received",
}


async def test_drop_before_forward_executes_from_scenario_fault_plan(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=30.0) as client:
        scenario_id = await _create_scenario(
            client,
            gate1_services["mcp_url"],
            fault_plan=[DROP_FAULT],
            expected_effect_count=1,
            observation={
                "oracle_checkpoints_ms": [0],
                "final_deadline_ms": 15000,
                "unknown_if_deadline_exceeded": True,
            },
        )
        run = await _start_run(client, scenario_id)
        assert run["state"] == "COMPLETED"
        assert run["result"] == "FAIL"
        assert run["config_snapshot"]["fault_plan"] == [DROP_FAULT]

        events = await _events(client, run["run_id"])
        fault_events = [event for event in events if event["event_type"] == "proxy.fault.fired"]
        scheduled = [event for event in events if event["event_type"] == "proxy.fault.scheduled"]
        assert len(fault_events) == 1
        assert len(scheduled) == 1
        assert scheduled[0]["attributes"]["fault_id"] == DROP_FAULT["id"]
        assert scheduled[0]["attributes"]["route"] == "proxy"
        assert fault_events[0]["attributes"]["fault_id"] == DROP_FAULT["id"]
        assert fault_events[0]["attributes"]["mcp_call_skipped"] is True

        executions = _fault_execution_rows(run["run_id"])
        assert len(executions) == 1
        execution = executions[0]
        assert execution["fault_id"] == DROP_FAULT["id"]
        assert execution["fault_type"] == "drop_before_forward"
        assert execution["injection_layer"] == "PROXY"
        assert execution["status"] == "COMPLETED"
        assert execution["seed"] == 7102026
        assert execution["fired_at"] is not None
        assert execution["completed_at"] is not None
        assert execution["outcome"]["route"] == "proxy"
        assert execution["outcome"]["trigger_observed"] is True
        assert not any(event["event_type"] == "server.execution.accepted" for event in events)
        assert OracleReader().snapshot("CASE-G1-001")["effect_count"] == 0

        exported = await client.get(
            f"/api/v1/runs/{run['run_id']}/report?format=pytest", headers=_headers()
        )
        assert exported.status_code == 200, exported.text
        source = exported.text
        assert "ASL_CONTROL_API_URL" in source
        compile(source, "exported_control_replay.py", "exec")

        snapshots = _snapshot_rows(run["run_id"])
        final = next(item for item in snapshots if item["checkpoint"] == "final")
        assert final["outcome"] == "NOT_DISPATCHED"
        assert final["snapshot"]["effect_count"] == 0
        assert final["snapshot"]["oracle_observed_outcome"] == "UNKNOWN"

        # The same drop produces a PASS when the Scenario declares zero
        # expected effects: the fault and the declared expectation are both
        # executed instead of the fault being silently ignored.
        zero_scenario_id = await _create_scenario(
            client,
            gate1_services["mcp_url"],
            fault_plan=[DROP_FAULT],
            expected_effect_count=0,
            observation={
                "oracle_checkpoints_ms": [0],
                "final_deadline_ms": 15000,
                "unknown_if_deadline_exceeded": True,
            },
        )
        zero_run = await _start_run(client, zero_scenario_id)
        assert zero_run["state"] == "COMPLETED"
        assert zero_run["result"] == "PASS"
        assert OracleReader().snapshot("CASE-G1-001")["effect_count"] == 0


async def test_drop_before_forward_cannot_pass_with_unscoped_effects(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    # A direct provider call without run attribution could belong to this run.
    # The Oracle must not synthesize NOT_DISPATCHED over that blind spot.
    async with httpx2.AsyncClient(timeout=10.0) as payment_client:
        paid = await payment_client.post(
            f"{gate1_services['payment_url']}/internal/refunds",
            json={
                "refund_case_id": "CASE-G1-001",
                "order_id": "ORDER-G1-001",
                "provider_payment_id": "PAY-G1-001",
                "amount_minor": 1000,
                "currency": "USD",
                "idempotency_key": f"unscoped-{uuid.uuid4()}",
            },
        )
    assert paid.status_code == 201, paid.text
    assert paid.json()["status"] == "COMMITTED"

    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=30.0) as client:
        scenario_id = await _create_scenario(
            client,
            gate1_services["mcp_url"],
            fault_plan=[DROP_FAULT],
            expected_effect_count=0,
            observation={
                "oracle_checkpoints_ms": [0],
                "final_deadline_ms": 15000,
                "unknown_if_deadline_exceeded": True,
            },
        )
        run = await _start_run(client, scenario_id)
        assert run["state"] == "COMPLETED"
        assert run["result"] == "UNKNOWN"
        assert run["result"] not in {"PASS", "FAIL"}

        snapshots = _snapshot_rows(run["run_id"])
        final = next(item for item in snapshots if item["checkpoint"] == "final")
        assert final["outcome"] == "UNKNOWN"
        assert final["snapshot"]["coverage"]["complete"] is False
        assert final["snapshot"]["error_code"] == "UNSCOPED_EFFECTS_PRESENT"


async def test_detached_late_commit_and_read_lag_are_observed_before_deadline(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    detach_fault = {
        "id": "SC-F-004A",
        "layer": "payment_simulator",
        "type": "detach_and_delay_commit",
        "trigger": "server.downstream.accepted",
        "delay_ms": 2500,
    }
    visibility_fault = {
        "id": "SC-F-004C",
        "layer": "read_model",
        "type": "delay_visibility",
        "trigger": "provider.effect.committed",
        "delay_ms": 500,
        "max_fires": 1,
    }
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=30.0) as client:
        scenario_id = await _create_scenario(
            client,
            gate1_services["mcp_url"],
            fault_plan=[detach_fault, visibility_fault],
            expected_effect_count=1,
            observation={
                "oracle_checkpoints_ms": [0, 500, 3000, 4000],
                "final_deadline_ms": 8000,
                "unknown_if_deadline_exceeded": True,
            },
        )
        run = await _start_run(client, scenario_id)
        assert run["state"] == "COMPLETED"
        assert run["result"] == "PASS"

        events = await _events(client, run["run_id"])
        fired_ids = {
            event["attributes"]["fault_id"]
            for event in events
            if event["event_type"] == "proxy.fault.fired"
        }
        assert fired_ids == {"SC-F-004A", "SC-F-004C"}
        scheduled_ids = {
            event["attributes"]["fault_id"]
            for event in events
            if event["event_type"] == "proxy.fault.scheduled"
        }
        assert scheduled_ids == fired_ids
        executions = {row["fault_id"]: row for row in _fault_execution_rows(run["run_id"])}
        assert set(executions) == {"SC-F-004A", "SC-F-004C"}
        assert all(row["status"] == "COMPLETED" for row in executions.values())
        assert executions["SC-F-004A"]["injection_layer"] == "PAYMENT_SIMULATOR"
        assert executions["SC-F-004C"]["injection_layer"] == "READ_MODEL"
        assert executions["SC-F-004A"]["outcome"]["trigger_observed"] is True
        # Read-lag is armed before the commit; the direct response is ACCEPTED,
        # so provider.effect.committed is not observed at injection time.
        assert executions["SC-F-004C"]["outcome"]["trigger_observed"] is False
        assert executions["SC-F-004C"]["outcome"]["provider_commit_observed"] is False
        execution_events = [
            event for event in events if event["event_type"] == "server.execution.accepted"
        ]
        assert len(execution_events) == 1
        assert execution_events[0]["server_execution_id"] is not None

        snapshots = _snapshot_rows(run["run_id"])
        checkpoint_outcomes = {
            item["checkpoint"]: item["outcome"]
            for item in snapshots
            if item["checkpoint"].startswith("observation.checkpoint.")
        }
        assert checkpoint_outcomes["observation.checkpoint.0ms"] == "IN_FLIGHT"
        assert checkpoint_outcomes["observation.checkpoint.500ms"] == "IN_FLIGHT"
        assert checkpoint_outcomes["observation.checkpoint.3000ms"] == "COMMITTED"
        assert checkpoint_outcomes["observation.checkpoint.4000ms"] == "COMMITTED"
        final = next(item for item in snapshots if item["checkpoint"] == "final")
        assert final["outcome"] == "COMMITTED"
        assert final["snapshot"]["effect_count"] == 1
        assert any(
            item["snapshot"].get("read_model_visible_status") == "VISIBLE"
            for item in snapshots
            if item["checkpoint"].startswith("observation.checkpoint.")
        )
        assert OracleReader().snapshot("CASE-G1-001")["effect_count"] == 1


async def test_short_observation_deadline_with_delayed_commit_is_unknown(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    detach_fault = {
        "id": "FC-SHORT-DEADLINE",
        "layer": "payment_simulator",
        "type": "detach_and_delay_commit",
        "trigger": "server.downstream.accepted",
        "delay_ms": 1200,
    }
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=30.0) as client:
        scenario_id = await _create_scenario(
            client,
            gate1_services["mcp_url"],
            fault_plan=[detach_fault],
            expected_effect_count=1,
            observation={
                "oracle_checkpoints_ms": [0],
                "final_deadline_ms": 300,
                "unknown_if_deadline_exceeded": True,
            },
        )
        run = await _start_run(client, scenario_id)
        assert run["state"] == "COMPLETED"
        assert run["result"] == "UNKNOWN"
        assert run["result"] not in {"PASS", "FAIL"}

        events = await _events(client, run["run_id"])
        finalized = next(event for event in events if event["event_type"] == "run.finalized")
        assert finalized["attributes"]["run_result"] == "UNKNOWN"
        assert any(
            event["event_type"] == "custom.observation.deadline_exceeded" for event in events
        )

        snapshots = _snapshot_rows(run["run_id"])
        final = next(item for item in snapshots if item["checkpoint"] == "final")
        assert final["outcome"] in {"IN_FLIGHT", "PENDING_VISIBILITY", "UNKNOWN"}

        report = (
            await client.get(f"/api/v1/runs/{run['run_id']}/report", headers=_headers())
        ).json()
        assert report["result"] == "UNKNOWN"
        assert report["result"] not in {"PASS", "FAIL"}

    # Let the detached timer finish before this test's database is reset so it
    # cannot write into a later test's fixture state.
    assert await _wait_oracle_outcome("CASE-G1-001", "COMMITTED", timeout=5.0)
    assert OracleReader().snapshot("CASE-G1-001")["effect_count"] == 1


@pytest.mark.parametrize(
    ("fault_type", "canonical_event"),
    [
        ("drop_response_after_commit", "proxy.response.dropped"),
        ("return_timeout_to_client", "client.timeout.observed"),
    ],
)
async def test_response_loss_uses_final_oracle_delta(
    api_factory: Any,
    gate1_services: dict[str, Any],
    fault_type: str,
    canonical_event: str,
) -> None:
    response_loss_fault = {
        "id": "FC-RESPONSE-LOSS",
        "layer": "proxy",
        "type": fault_type,
        "trigger": "provider.effect.committed",
    }
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=30.0) as client:
        scenario_id = await _create_scenario(
            client,
            gate1_services["mcp_url"],
            fault_plan=[response_loss_fault],
            expected_effect_count=1,
            observation={
                "oracle_checkpoints_ms": [0],
                "final_deadline_ms": 15000,
                "unknown_if_deadline_exceeded": True,
            },
        )
        run = await _start_run(client, scenario_id)
        assert run["state"] == "COMPLETED"
        assert run["result"] == "PASS", "the committed effect must decide the verdict"

        events = await _events(client, run["run_id"])
        assert any(
            event["event_type"] == "proxy.fault.fired"
            and event["attributes"]["fault_id"] == response_loss_fault["id"]
            for event in events
        )
        assert any(event["event_type"] == canonical_event for event in events)
        assert any(
            event["event_type"] == "proxy.fault.fired"
            and event["attributes"].get("execution_origin") == "PROXY"
            for event in events
        )
        # The client never retained the tool response, so a worker-synthesized
        # server execution event would be false evidence.
        assert not any(event["event_type"] == "server.execution.accepted" for event in events)
        assert OracleReader().snapshot("CASE-G1-001")["effect_count"] == 1


async def test_server_execution_id_is_captured_from_mcp_response(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=30.0) as client:
        scenario_id = await _create_scenario(
            client,
            gate1_services["mcp_url"],
            fault_plan=[],
            expected_effect_count=1,
            observation={
                "oracle_checkpoints_ms": [0],
                "final_deadline_ms": 15000,
                "unknown_if_deadline_exceeded": True,
            },
        )
        run = await _start_run(client, scenario_id)
        assert run["state"] == "COMPLETED"
        assert run["result"] == "PASS"

        events = await _events(client, run["run_id"])
        execution = next(
            event for event in events if event["event_type"] == "server.execution.accepted"
        )
        server_execution_id = execution["server_execution_id"]
        assert server_execution_id is not None
        assert execution["attempt_id"] is not None
        assert execution["mcp_request_record_id"] is not None
        assert execution["jsonrpc_request_id"] is not None

        downstream = next(
            event for event in events if event["event_type"] == "server.downstream.accepted"
        )
        assert downstream["attributes"]["result"]["server_execution_id"] == server_execution_id

        with psycopg.connect(CONTROL_URL) as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT id::text, mcp_request_record_id::text, component_name, phase "
                "FROM control.server_executions WHERE id = %s",
                (server_execution_id,),
            )
            row = cur.fetchone()
        assert row is not None
        assert row[0] == server_execution_id
        assert row[1] == execution["mcp_request_record_id"]
        assert row[2:] == ("reference-mcp-server", "accepted")


async def test_unsupported_fault_type_is_rejected_with_422(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    unsupported = {
        "id": "SC-F-LEGACY-CANCEL",
        "layer": "test_driver",
        "type": "legacy_cancel_notification",
        "trigger": "server.downstream.accepted",
        "at_ms": 100,
    }
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=30.0) as client:
        scenario_id = await _create_scenario(
            client,
            gate1_services["mcp_url"],
            fault_plan=[unsupported],
            expected_effect_count=0,
            observation={
                "oracle_checkpoints_ms": [0],
                "final_deadline_ms": 15000,
                "unknown_if_deadline_exceeded": True,
            },
        )
        rejected = await client.post(
            "/api/v1/runs", headers=_headers(), json={"scenario_id": scenario_id}
        )
        assert rejected.status_code == 422
        assert "legacy_cancel_notification" in rejected.json()["message"]


async def test_unsupported_fault_combination_finalizes_error_unknown(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    drop_fault = {
        "id": "FC-COMBINED-DROP",
        "layer": "proxy",
        "type": "drop_before_forward",
        "trigger": "proxy.request.received",
    }
    detach_fault = {
        "id": "FC-COMBINED-DETACH",
        "layer": "payment_simulator",
        "type": "detach_and_delay_commit",
        "trigger": "server.downstream.accepted",
        "delay_ms": 500,
    }
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=30.0) as client:
        scenario_id = await _create_scenario(
            client,
            gate1_services["mcp_url"],
            fault_plan=[drop_fault, detach_fault],
            expected_effect_count=0,
            observation={
                "oracle_checkpoints_ms": [0],
                "final_deadline_ms": 15000,
                "unknown_if_deadline_exceeded": True,
            },
        )
        rejected = await client.post(
            "/api/v1/runs", headers=_headers(), json={"scenario_id": scenario_id}
        )
        assert rejected.status_code == 422
        assert "cannot be combined" in rejected.json()["message"]
        assert OracleReader().snapshot("CASE-G1-001")["effect_count"] == 0


CHANGED_PAYLOAD_FAULT = {
    "id": "SC-F-008",
    "layer": "agent",
    "type": "retry_with_changed_effect_payload",
    "trigger": "agent.retry.decision",
}


async def test_changed_payload_retry_uses_same_key_and_gets_domain_error(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=20.0) as client:
        scenario_id = await _create_scenario(
            client,
            gate1_services["mcp_url"],
            fault_plan=[CHANGED_PAYLOAD_FAULT],
            expected_effect_count=1,
            observation={
                "oracle_checkpoints_ms": [0],
                "final_deadline_ms": 15000,
                "unknown_if_deadline_exceeded": True,
            },
        )
        run = await _start_run(client, scenario_id)
        assert run["state"] == "COMPLETED"
        assert run["run_id"]
        snap = OracleReader().snapshot("CASE-G1-001", run_id=run["run_id"], order_id="ORDER-G1-001")
        assert snap["effect_count"] == 1
        events = await _events(client, run["run_id"])
    assert any(event["event_type"] == "agent.retry.decision" for event in events)
    assert any(
        "IDEMPOTENCY_KEY_PAYLOAD_MISMATCH" in str(event.get("attributes")) for event in events
    )


async def test_proxy_fault_type_with_wrong_layer_is_rejected(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    wrong_layer = {
        "id": "FC-WRONG-LAYER",
        "layer": "agent",
        "type": "drop_before_forward",
        "trigger": "proxy.request.received",
    }
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=20.0) as client:
        scenario_id = await _create_scenario(
            client,
            gate1_services["mcp_url"],
            fault_plan=[wrong_layer],
            expected_effect_count=0,
            observation={
                "oracle_checkpoints_ms": [0],
                "final_deadline_ms": 15000,
                "unknown_if_deadline_exceeded": True,
            },
        )
        rejected = await client.post(
            "/api/v1/runs", headers=_headers(), json={"scenario_id": scenario_id}
        )
    assert rejected.status_code == 422
    assert "layer=proxy" in rejected.json()["message"]


async def test_replay_applies_the_same_fault_compiler(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    twice = {
        "id": "FC-REPLAY-TWICE",
        "layer": "proxy",
        "type": "drop_before_forward",
        "trigger": "proxy.request.received",
        "max_fires": 2,
    }
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=20.0) as client:
        scenario_id = await _create_scenario(
            client,
            gate1_services["mcp_url"],
            fault_plan=[twice],
            expected_effect_count=0,
            observation={
                "oracle_checkpoints_ms": [0],
                "final_deadline_ms": 15000,
                "unknown_if_deadline_exceeded": True,
            },
        )
        run_id = _insert_terminal_run(scenario_id)
        rejected = await client.post(f"/api/v1/runs/{run_id}/replay", headers=_headers(), json={})

    assert rejected.status_code == 422
    assert "max_fires=1" in rejected.json()["message"]


async def test_replay_rejects_proxy_faults_before_sandbox_provisioning(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=20.0) as client:
        scenario_id = await _create_scenario(
            client,
            gate1_services["mcp_url"],
            fault_plan=[DROP_FAULT],
            expected_effect_count=1,
            observation={
                "oracle_checkpoints_ms": [0],
                "final_deadline_ms": 15000,
                "unknown_if_deadline_exceeded": True,
            },
        )
        run_id = _insert_terminal_run(scenario_id)
        rejected = await client.post(f"/api/v1/runs/{run_id}/replay", headers=_headers(), json={})

    assert rejected.status_code == 422
    assert "replay of proxy-layer faults" in rejected.json()["message"]


async def test_component_evidence_originates_from_mcp(
    api_factory: Any, gate1_services: dict[str, Any], monkeypatch: Any
) -> None:
    monkeypatch.setenv("ASL_COMPONENT_EVIDENCE", "true")
    monkeypatch.delenv("ASL_COMPONENT_EVIDENCE_BASE_URL", raising=False)
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=30.0) as client:
        scenario_id = await _create_scenario(
            client,
            gate1_services["mcp_url"],
            fault_plan=[],
            expected_effect_count=1,
            observation={
                "oracle_checkpoints_ms": [0],
                "final_deadline_ms": 15000,
                "unknown_if_deadline_exceeded": True,
            },
        )
        run = await _start_run(client, scenario_id)
        assert run["state"] == "COMPLETED"
        assert run["result"] == "PASS"
        events = await _events(client, run["run_id"])
        required = {
            "server.execution.accepted",
            "server.downstream.accepted",
            "server.response.started",
            "provider.effect.accepted",
            "provider.effect.committed",
            "read_model.effect.visible",
            "oracle.snapshot.completed",
            "oracle.outcome.classified",
        }
        for _ in range(50):
            if required.issubset({event["event_type"] for event in events}):
                break
            await asyncio.sleep(0.1)
            events = await _events(client, run["run_id"])

    accepted = [event for event in events if event["event_type"] == "server.downstream.accepted"]
    assert len(accepted) == 1
    assert accepted[0]["attributes"]["provenance"] == "component_reported"
    assert accepted[0]["source_component"] == "mcp_server"
    committed = [event for event in events if event["event_type"] == "provider.effect.committed"]
    assert len(committed) == 1
    assert committed[0]["attributes"]["provenance"] == "component_reported"
    assert committed[0]["source_component"] == "payment_simulator"
    provider_accepted = [
        event for event in events if event["event_type"] == "provider.effect.accepted"
    ]
    assert len(provider_accepted) == 1
    assert provider_accepted[0]["attributes"]["provenance"] == "component_reported"
    execution = [event for event in events if event["event_type"] == "server.execution.accepted"]
    assert len(execution) == 1
    assert execution[0]["attributes"]["provenance"] == "component_reported"
    response_started = [
        event for event in events if event["event_type"] == "server.response.started"
    ]
    assert len(response_started) == 1
    oracle_snapshots = [
        event for event in events if event["event_type"] == "oracle.snapshot.completed"
    ]
    assert len(oracle_snapshots) >= 2
    assert all(event["source_component"] == "oracle" for event in oracle_snapshots)
    oracle_outcomes = [
        event for event in events if event["event_type"] == "oracle.outcome.classified"
    ]
    assert len(oracle_outcomes) >= 2
    read_model = [event for event in events if event["event_type"] == "read_model.effect.visible"]
    assert len(read_model) == 1
    assert read_model[0]["attributes"]["authoritative"] is False
    assert "custom.evidence.producer_missing" not in {event["event_type"] for event in events}
