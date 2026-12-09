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
from psycopg.types.json import Jsonb

from packages.contracts.loader import load_raw
from services.api.replay_manifest import seal_config_snapshot, verify_snapshot_integrity
from services.faults.compiler import FaultCompileError, compile_fault_plan
from services.oracle.reader import OracleReader
from services.worker.store import RunStore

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


def _payment_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {os.environ.get('ASL_PAYMENT_INTERNAL_TOKEN', '')}"}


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
    client: httpx2.AsyncClient, run_id: str, timeout: float = 60.0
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
    seed: int = 7102026,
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
            "seed": seed,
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


async def _start_run(
    client: httpx2.AsyncClient, scenario_id: str, *, timeout: float = 20.0
) -> dict[str, Any]:
    started = await client.post(
        "/api/v1/runs", headers=_headers(), json={"scenario_id": scenario_id}
    )
    assert started.status_code == 202, started.text
    return await _wait_run(client, started.json()["run_id"], timeout=timeout)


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


def _tamper_replay_snapshot(run_id: str, *, target: str) -> None:
    with psycopg.connect(CONTROL_URL) as conn, conn.cursor() as cur:
        cur.execute("SELECT config_snapshot FROM control.runs WHERE id = %s", (run_id,))
        row = cur.fetchone()
        assert row is not None
        snapshot = dict(row[0])
        if target == "manifest":
            snapshot["replay_manifest"]["replay"]["seed"] = 999_999
        elif target == "snapshot":
            snapshot["sandbox"] = {"tampered": True}
        else:
            raise AssertionError(f"unknown tamper target: {target}")
        cur.execute(
            "UPDATE control.runs SET config_snapshot = %s WHERE id = %s",
            (Jsonb(snapshot), run_id),
        )


def _tamper_config_snapshot(run_id: str) -> None:
    with psycopg.connect(CONTROL_URL) as conn, conn.cursor() as cur:
        cur.execute("SELECT config_snapshot FROM control.runs WHERE id = %s", (run_id,))
        row = cur.fetchone()
        assert row is not None
        snapshot = dict(row[0])
        snapshot["max_duration_seconds"] = 1
        cur.execute(
            "UPDATE control.runs SET config_snapshot = %s WHERE id = %s",
            (Jsonb(snapshot), run_id),
        )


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


def _insert_terminal_run(
    scenario_id: str,
    *,
    fault_plan: list[dict[str, Any]] | None = None,
    scenario_hash: str | None = None,
    overrides: dict[str, Any] | None = None,
    seal: bool = False,
) -> str:
    """Create a terminal run with the replayable source snapshot replay checks."""
    with psycopg.connect(CONTROL_URL) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT project_id, target_id, protocol_profile, seed, content_hash, "
            "scenario_json FROM control.scenarios WHERE id = %s",
            (scenario_id,),
        )
        row = cur.fetchone()
        assert row is not None
        project_id, target_id, protocol_profile, seed, content_hash, scenario_json = row
        snapshot = {
            "scenario_hash": scenario_hash or content_hash,
            "target_ref": str(target_id),
            "protocol_profile": protocol_profile,
            "max_duration_seconds": 180,
            "cost_budget_usd": None,
            "adapter": "scripted",
            "agent_profile": {},
            "strategy": "single_attempt",
            "strategy_config": {},
            "provider_profile": {},
            "attempt_plan": {},
            "fault_plan": (
                fault_plan if fault_plan is not None else scenario_json.get("fault_plan") or []
            ),
            "observation": scenario_json.get("observation") or {},
            "component_evidence_required": False,
        }
        if overrides:
            snapshot.update(overrides)
        if not overrides or "attempt_plan" not in overrides:
            try:
                compiled = compile_fault_plan(
                    snapshot["fault_plan"],
                    mode="replay",
                    strategy=str(snapshot["agent_profile"].get("strategy", "single_attempt")),
                )
            except (FaultCompileError, AttributeError):
                pass
            else:
                snapshot["attempt_plan"] = compiled.attempt_plan
                if not overrides or "fault_compiler" not in overrides:
                    snapshot["fault_compiler"] = {
                        "version": 1,
                        "executable": compiled.executable,
                        "attempts": compiled.attempt_plan["attempts"],
                        "routes": [
                            {"id": item.id, "type": item.type, "route": item.route}
                            for item in compiled.items
                        ],
                    }
        if seal:
            snapshot = seal_config_snapshot(snapshot)
        cur.execute(
            "INSERT INTO control.runs "
            "(project_id, scenario_id, state, result, protocol_profile, "
            " agent_adapter, seed, config_snapshot, started_at, finished_at) "
            "VALUES (%s, %s, 'COMPLETED', 'FAIL', %s, 'scripted', %s, %s, now(), now()) "
            "RETURNING id",
            (project_id, scenario_id, protocol_profile, seed, Jsonb(snapshot)),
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

        report = (
            await client.get(f"/api/v1/runs/{run['run_id']}/report", headers=_headers())
        ).json()
        assert len(report["faults"]) == 1
        reported = report["faults"][0]
        assert reported["fault_id"] == DROP_FAULT["id"]
        assert reported["type"] == "drop_before_forward"
        assert reported["layer"] == "proxy"
        assert reported["status"] == "COMPLETED"
        assert reported["scheduled_at"] is not None
        assert reported["fired_at"] is not None
        assert reported["completed_at"] is not None
        assert reported["scheduled_at"] <= reported["fired_at"] <= reported["completed_at"]

        exported = await client.get(
            f"/api/v1/runs/{run['run_id']}/report?format=pytest", headers=_headers()
        )
        assert exported.status_code == 200, exported.text
        source = exported.text
        assert "ASL_CONTROL_API_URL" in source
        assert "SOURCE_RUN_ID" in source
        assert "/replay" in source and "replay_of_run_id" in source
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
            headers=_payment_headers(),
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
        "delay_ms": 10000,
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
    async with httpx2.AsyncClient(base_url=api_url, timeout=60.0) as client:
        scenario_id = await _create_scenario(
            client,
            gate1_services["mcp_url"],
            fault_plan=[detach_fault, visibility_fault],
            expected_effect_count=1,
            observation={
                "oracle_checkpoints_ms": [0, 1000, 12000, 14000],
                "final_deadline_ms": 20000,
                "unknown_if_deadline_exceeded": True,
            },
        )
        run = await _start_run(client, scenario_id, timeout=60.0)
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
        assert checkpoint_outcomes["observation.checkpoint.1000ms"] == "IN_FLIGHT"
        assert checkpoint_outcomes["observation.checkpoint.12000ms"] == "COMMITTED"
        assert checkpoint_outcomes["observation.checkpoint.14000ms"] == "COMMITTED"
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
        # The 300ms observation window starts after the MCP call returns, while
        # this timer starts at provider accept. A 1200ms delay was short enough
        # that worker overhead on Windows could consume most of the gap and let
        # the commit land inside the window, flipping UNKNOWN to PASS. 3000ms
        # keeps the commit outside the window on slow runners while still
        # staying inside the 5s post-run wait below.
        "delay_ms": 3000,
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


async def test_replay_executes_proxy_faults_with_a_manifest(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    from services.api.replay_manifest import verify_replay_manifest, verify_replay_snapshot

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
        source = await _start_run(client, scenario_id)
        assert source["state"] == "COMPLETED", source

        started = await client.post(
            f"/api/v1/runs/{source['run_id']}/replay", headers=_headers(), json={}
        )
        assert started.status_code == 202, started.text
        payload = started.json()
        assert payload["seed"] == source["seed"]
        manifest = payload["config_snapshot"]["replay_manifest"]
        assert manifest["source"]["run_id"] == source["run_id"]
        assert manifest["replay"]["fault_plan"][0]["id"] == DROP_FAULT["id"]
        assert "fault_plan" in manifest["restored"]
        assert "target_ref" in manifest["restored"]
        assert manifest["schema_version"] == 2
        verify_replay_manifest(manifest)
        verify_replay_snapshot(payload["config_snapshot"])

        replay_run = await _wait_run(client, payload["run_id"])
        assert replay_run["state"] == "COMPLETED"
        assert replay_run["result"] == "PASS"
        stored = replay_run["config_snapshot"]["replay_manifest"]
        assert stored["manifest_sha256"] == manifest["manifest_sha256"]
        verify_replay_manifest(stored)
        verify_replay_snapshot(replay_run["config_snapshot"])
        rows = _fault_execution_rows(payload["run_id"])
        assert rows
        assert rows[0]["fault_id"] == DROP_FAULT["id"]
        assert rows[0]["status"] == "COMPLETED"


async def test_replay_with_component_evidence_and_proxy_fault_installs_channel(
    api_factory: Any, gate1_services: dict[str, Any], monkeypatch: Any
) -> None:
    from services.api.replay_manifest import verify_replay_snapshot

    monkeypatch.setenv("ASL_COMPONENT_EVIDENCE", "true")
    monkeypatch.delenv("ASL_COMPONENT_EVIDENCE_BASE_URL", raising=False)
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
        source = await _start_run(client, scenario_id)
        assert source["state"] == "COMPLETED"
        assert source["config_snapshot"]["component_evidence_required"] is True

        started = await client.post(
            f"/api/v1/runs/{source['run_id']}/replay", headers=_headers(), json={}
        )
        assert started.status_code == 202, started.text
        payload = started.json()
        snapshot = payload["config_snapshot"]
        manifest = snapshot["replay_manifest"]
        assert snapshot["component_evidence_required"] is True
        assert manifest["replay"]["component_evidence_required"] is True
        assert "component_evidence_required" in manifest["restored"]
        verify_replay_snapshot(snapshot)

        replay_run = await _wait_run(client, payload["run_id"])
        assert replay_run["state"] == "COMPLETED"
        assert replay_run["result"] == "PASS"
        events = await _events(client, payload["run_id"])
        required = {
            "proxy.fault.fired",
            "oracle.snapshot.completed",
            "oracle.outcome.classified",
        }
        for _ in range(50):
            if required.issubset({event["event_type"] for event in events}):
                break
            await asyncio.sleep(0.1)
            events = await _events(client, payload["run_id"])

    rows = _fault_execution_rows(payload["run_id"])
    assert rows
    assert rows[0]["fault_id"] == DROP_FAULT["id"]
    assert rows[0]["status"] == "COMPLETED"
    assert any(event["event_type"] == "proxy.fault.fired" for event in events)
    oracle_snapshots = [
        event for event in events if event["event_type"] == "oracle.snapshot.completed"
    ]
    assert oracle_snapshots
    assert all(event["source_component"] == "oracle" for event in oracle_snapshots)


async def test_create_run_with_blank_payment_internal_token_returns_503(
    api_factory: Any, gate1_services: dict[str, Any], monkeypatch: Any
) -> None:
    monkeypatch.setenv("ASL_COMPONENT_EVIDENCE", "true")
    monkeypatch.setenv("ASL_PAYMENT_INTERNAL_TOKEN", "   ")
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=20.0) as client:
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
        rejected = await client.post(
            "/api/v1/runs", headers=_headers(), json={"scenario_id": scenario_id}
        )

    assert rejected.status_code == 503
    assert rejected.json()["message"] == "component evidence channel is unavailable"
    with psycopg.connect(CONTROL_URL) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT id, state, result, error_code FROM control.runs WHERE scenario_id = %s",
            (scenario_id,),
        )
        row = cur.fetchone()
        assert row is not None
        run_id, state, result, error_code = row
        assert (state, result, error_code) == (
            "ERROR",
            "ERROR",
            "COMPONENT_EVIDENCE_UNAVAILABLE",
        )
        cur.execute(
            "SELECT count(*) FROM control.component_capabilities WHERE run_id = %s",
            (run_id,),
        )
        capability_count = cur.fetchone()
        assert capability_count is not None
        assert capability_count[0] == 3
    payment_dsn = os.environ["PAYMENT_DATABASE_URL"].replace("+psycopg", "")
    with psycopg.connect(payment_dsn) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT count(*) FROM provider.evidence_channels WHERE run_id = %s",
            (str(run_id),),
        )
        channel_count = cur.fetchone()
        assert channel_count is not None
        assert channel_count[0] == 0


async def test_replay_with_blank_payment_internal_token_returns_503(
    api_factory: Any, gate1_services: dict[str, Any], monkeypatch: Any
) -> None:
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=20.0) as client:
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
        source_id = _insert_terminal_run(
            scenario_id, overrides={"component_evidence_required": True}
        )
        monkeypatch.setenv("ASL_PAYMENT_INTERNAL_TOKEN", "")
        rejected = await client.post(
            f"/api/v1/runs/{source_id}/replay", headers=_headers(), json={}
        )

    assert rejected.status_code == 503
    assert rejected.json()["message"] == "component evidence channel is unavailable"
    with psycopg.connect(CONTROL_URL) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT state, result, error_code FROM control.runs "
            "WHERE config_snapshot->>'replay_of_run_id' = %s",
            (str(source_id),),
        )
        row = cur.fetchone()
    assert row is not None
    assert row == ("ERROR", "ERROR", "COMPONENT_EVIDENCE_UNAVAILABLE")


async def test_replay_restores_source_config_and_modified_seed(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    from services.api.replay_manifest import verify_replay_manifest

    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=30.0) as client:
        scenario_id = await _create_scenario(
            client,
            gate1_services["mcp_url"],
            fault_plan=[],
            expected_effect_count=1,
            observation={
                "oracle_checkpoints_ms": [0, 1000],
                "final_deadline_ms": 15000,
                "unknown_if_deadline_exceeded": True,
            },
        )
        created = await client.post(
            "/api/v1/runs",
            headers=_headers(),
            json={
                "scenario_id": scenario_id,
                "max_duration_seconds": 7,
                "cost_budget_usd": 0,
            },
        )
        assert created.status_code == 202, created.text
        source = await _wait_run(client, created.json()["run_id"])

        same_seed = await client.post(
            f"/api/v1/runs/{source['run_id']}/replay",
            headers=_headers(),
            json={"seed": 5},
        )
        assert same_seed.status_code == 422

        replayed = await client.post(
            f"/api/v1/runs/{source['run_id']}/replay",
            headers=_headers(),
            json={"replay_mode": "modified_seed"},
        )
        assert replayed.status_code == 202, replayed.text
        payload = replayed.json()
        assert payload["seed"] == source["seed"] + 1
        snapshot = payload["config_snapshot"]
        assert snapshot["max_duration_seconds"] == 7
        assert snapshot["cost_budget_usd"] == 0
        manifest = snapshot["replay_manifest"]
        assert manifest["source"]["seed"] == source["seed"]
        assert manifest["replay"]["seed"] == source["seed"] + 1
        assert manifest["restored"] == sorted(manifest["restored"])
        assert "seed" in manifest["overridden"]
        assert "seed" not in manifest["restored"]
        assert set(manifest["restored"]).isdisjoint(manifest["overridden"])
        assert "initial_state" in manifest["restored"]
        assert "expected_contract" in manifest["restored"]
        assert "fallbacks" not in manifest
        assert manifest["replay"]["initial_state"] == _initial_state()
        assert manifest["replay"]["expected_contract"]["expected_effect_count_for_this_arm"] == 1
        verify_replay_manifest(manifest)

        replay_run = await _wait_run(client, payload["run_id"])
        assert replay_run["config_snapshot"]["max_duration_seconds"] == 7
        assert replay_run["config_snapshot"]["cost_budget_usd"] == 0
        assert replay_run["seed"] == source["seed"] + 1

        explicit = await client.post(
            f"/api/v1/runs/{source['run_id']}/replay",
            headers=_headers(),
            json={
                "replay_mode": "modified_seed",
                "seed": 42,
                "target_override": source["config_snapshot"]["target_ref"],
            },
        )
        assert explicit.status_code == 202, explicit.text
        explicit_manifest = explicit.json()["config_snapshot"]["replay_manifest"]
        assert explicit_manifest["replay"]["seed"] == 42
        assert "target_ref" in explicit_manifest["overridden"]
        assert "seed" in explicit_manifest["overridden"]
        assert set(explicit_manifest["restored"]).isdisjoint(explicit_manifest["overridden"])
        verify_replay_manifest(explicit_manifest)
        assert (await _wait_run(client, explicit.json()["run_id"]))["seed"] == 42


async def test_replay_rejects_a_stale_scenario_hash(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=20.0) as client:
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
        run_id = _insert_terminal_run(scenario_id, scenario_hash="0" * 64)
        rejected = await client.post(f"/api/v1/runs/{run_id}/replay", headers=_headers(), json={})

    assert rejected.status_code == 409
    assert "scenario content changed" in rejected.json()["message"]


async def test_replay_uses_the_source_snapshot_not_the_current_scenario(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    api_url = api_factory()
    source_observation = {
        "oracle_checkpoints_ms": [0],
        "final_deadline_ms": 9000,
        "unknown_if_deadline_exceeded": True,
    }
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
        run_id = _insert_terminal_run(
            scenario_id,
            overrides={
                "observation": source_observation,
                "max_duration_seconds": 11,
            },
        )
        started = await client.post(f"/api/v1/runs/{run_id}/replay", headers=_headers(), json={})
        assert started.status_code == 202, started.text
        manifest = started.json()["config_snapshot"]["replay_manifest"]
        assert manifest["replay"]["observation"] == source_observation
        assert manifest["replay"]["max_duration_seconds"] == 11
        assert "fault_compiler" in manifest["replay"]

        replay_run = await _wait_run(client, started.json()["run_id"])
        assert replay_run["config_snapshot"]["observation"] == source_observation
        assert replay_run["config_snapshot"]["max_duration_seconds"] == 11


async def test_replay_rejects_configuration_drift_and_invalid_snapshots(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=20.0) as client:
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
        cases: list[tuple[dict[str, Any], str]] = [
            ({"strategy": "mystery"}, "agent strategy changed"),
            (
                {"protocol_profile": "mcp-http-2025-11-25"},
                "protocol profile changed",
            ),
            ({"attempt_plan": {"attempts": 99}}, "attempt plan"),
            ({"agent_profile": []}, "invalid field types"),
            ({"target_ref": "not-a-uuid"}, "invalid target_ref"),
        ]
        for overrides, message in cases:
            run_id = _insert_terminal_run(scenario_id, overrides=overrides)
            rejected = await client.post(
                f"/api/v1/runs/{run_id}/replay", headers=_headers(), json={}
            )
            assert rejected.status_code == 409, (overrides, rejected.text)
            assert message in rejected.json()["message"], (overrides, rejected.json())


async def test_replay_preserves_a_seed_larger_than_32_bits(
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
            seed=3_000_000_000,
        )
        source = await _start_run(client, scenario_id)
        started = await client.post(
            f"/api/v1/runs/{source['run_id']}/replay", headers=_headers(), json={}
        )
        assert started.status_code == 202, started.text
        assert started.json()["seed"] == 3_000_000_000
        replay_run = await _wait_run(client, started.json()["run_id"])
        assert replay_run["seed"] == 3_000_000_000

        modified = await client.post(
            f"/api/v1/runs/{source['run_id']}/replay",
            headers=_headers(),
            json={"replay_mode": "modified_seed", "seed": 3_000_000_001},
        )
        assert modified.status_code == 202, modified.text
        assert modified.json()["seed"] == 3_000_000_001
        modified_run = await _wait_run(client, modified.json()["run_id"])
        assert modified_run["seed"] == 3_000_000_001


async def test_replay_at_the_jcs_seed_maximum_requires_an_explicit_seed(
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
            seed=2**53 - 1,
        )
        source = await _start_run(client, scenario_id)

        rejected = await client.post(
            f"/api/v1/runs/{source['run_id']}/replay",
            headers=_headers(),
            json={"replay_mode": "modified_seed"},
        )
        assert rejected.status_code == 422, rejected.text
        assert "explicit seed" in rejected.json()["message"]

        for bad_seed in (2**53, -1):
            out_of_range = await client.post(
                f"/api/v1/runs/{source['run_id']}/replay",
                headers=_headers(),
                json={"replay_mode": "modified_seed", "seed": bad_seed},
            )
            assert out_of_range.status_code == 422, (bad_seed, out_of_range.text)

        explicit = await client.post(
            f"/api/v1/runs/{source['run_id']}/replay",
            headers=_headers(),
            json={"replay_mode": "modified_seed", "seed": 7},
        )
        assert explicit.status_code == 202, explicit.text
        assert explicit.json()["seed"] == 7
        assert (await _wait_run(client, explicit.json()["run_id"]))["seed"] == 7


async def test_database_rejects_seeds_above_the_jcs_safe_maximum(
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
        maximum = 2**53 - 1
        insert_scenario = (
            "INSERT INTO control.scenarios "
            "(project_id, target_id, contract_id, name, protocol_profile, seed, "
            " scenario_json, content_hash) "
            "SELECT project_id, target_id, contract_id, %s, protocol_profile, %s, "
            "scenario_json, content_hash FROM control.scenarios WHERE id = %s"
        )
        with psycopg.connect(CONTROL_URL, autocommit=True) as conn, conn.cursor() as cur:
            with pytest.raises(psycopg.errors.CheckViolation):
                cur.execute(
                    insert_scenario,
                    (f"seed-over-max-{uuid.uuid4().hex[:8]}", maximum + 1, scenario_id),
                )
            cur.execute(
                insert_scenario,
                (f"seed-at-max-{uuid.uuid4().hex[:8]}", maximum, scenario_id),
            )

        source = await _start_run(client, scenario_id)
        with psycopg.connect(CONTROL_URL, autocommit=True) as conn, conn.cursor() as cur:
            with pytest.raises(psycopg.errors.CheckViolation):
                cur.execute(
                    "UPDATE control.runs SET seed = %s WHERE id = %s",
                    (maximum + 1, source["run_id"]),
                )
            cur.execute(
                "UPDATE control.runs SET seed = %s WHERE id = %s",
                (maximum, source["run_id"]),
            )


async def test_get_run_rejects_a_tampered_replay_snapshot(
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
        source = await _start_run(client, scenario_id)
        replays = []
        for _ in range(2):
            started = await client.post(
                f"/api/v1/runs/{source['run_id']}/replay", headers=_headers(), json={}
            )
            assert started.status_code == 202, started.text
            replays.append(started.json())

        for payload, target in zip(replays, ("manifest", "snapshot"), strict=True):
            _tamper_replay_snapshot(payload["run_id"], target=target)
            rejected = await client.get(f"/api/v1/runs/{payload['run_id']}", headers=_headers())
            assert rejected.status_code == 500, (target, rejected.text)
            assert "integrity check failed" in rejected.json()["message"]


async def test_normal_run_snapshots_are_sealed_and_tamper_evident(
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
        source = await _start_run(client, scenario_id)
        seal = source["config_snapshot"]["snapshot_seal"]
        assert seal["schema_version"] == 1
        assert len(str(seal["sha256"])) == 64

        # A sealed source is verified and recorded as sealed in the manifest.
        started = await client.post(
            f"/api/v1/runs/{source['run_id']}/replay", headers=_headers(), json={}
        )
        assert started.status_code == 202, started.text
        manifest = started.json()["config_snapshot"]["replay_manifest"]
        assert manifest["source"]["sealed"] is True
        await _wait_run(client, started.json()["run_id"])

        # Editing a sealed normal-source field fails closed on read and replay.
        tampered = await _start_run(client, scenario_id)
        _tamper_config_snapshot(tampered["run_id"])
        rejected = await client.get(f"/api/v1/runs/{tampered['run_id']}", headers=_headers())
        assert rejected.status_code == 500, rejected.text
        assert "integrity check failed" in rejected.json()["message"]
        replay_rejected = await client.post(
            f"/api/v1/runs/{tampered['run_id']}/replay", headers=_headers(), json={}
        )
        assert replay_rejected.status_code == 409, replay_rejected.text
        assert replay_rejected.json()["message"] == "source run snapshot integrity check failed"

        # Legacy snapshots without a seal remain replayable and are marked so.
        legacy_run_id = _insert_terminal_run(scenario_id)
        legacy = await client.post(
            f"/api/v1/runs/{legacy_run_id}/replay", headers=_headers(), json={}
        )
        assert legacy.status_code == 202, legacy.text
        legacy_manifest = legacy.json()["config_snapshot"]["replay_manifest"]
        assert legacy_manifest["source"]["sealed"] is False
        await _wait_run(client, legacy.json()["run_id"])


async def test_get_run_rejects_a_non_object_config_snapshot(api_factory: Any) -> None:
    """A malformed snapshot is not a legacy unsealed snapshot; fail closed."""
    api_url = api_factory()
    run_id = RunStore(CONTROL_URL).create_fixture_run()["run_id"]
    with psycopg.connect(CONTROL_URL) as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE control.runs SET config_snapshot = '[]'::jsonb WHERE id = %s",
            (run_id,),
        )

    async with httpx2.AsyncClient(base_url=api_url, timeout=10.0) as client:
        rejected = await client.get(f"/api/v1/runs/{run_id}", headers=_headers())

    assert rejected.status_code == 500, rejected.text
    assert "integrity check failed" in rejected.json()["message"]


async def test_replay_rejects_a_non_integer_expected_effect_count(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    """A malformed restored expected count is a replay conflict, not a crash."""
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
        run_id = _insert_terminal_run(
            scenario_id,
            overrides={
                "expected_contract": {"expected_effect_count_for_this_arm": "not-an-int"},
            },
            seal=True,
        )
        rejected = await client.post(f"/api/v1/runs/{run_id}/replay", headers=_headers(), json={})

    assert rejected.status_code == 409, rejected.text
    assert "expected_effect_count_for_this_arm" in rejected.json()["message"]


class _FinalizeUnknownRunner:
    """Finalize without MCP so a creation-time test needs no real target."""

    async def __call__(self, store: Any, **kwargs: Any) -> dict[str, Any]:
        store.finalize_run(kwargs["run_id"], state="COMPLETED", result="UNKNOWN")
        return {"result": "UNKNOWN"}


async def test_run_snapshot_is_resealed_after_isolation_metadata(
    api_factory: Any,
    gate1_services: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The database isolation block must be inside the persisted seal."""
    monkeypatch.setattr("services.api.app.run_database_name", lambda run_id: "asl_run_test")
    monkeypatch.setattr("services.api.app.create_run_database", lambda run_id: "asl_run_test")
    monkeypatch.setattr(
        "services.api.app.create_provider_run_database", lambda run_id: "asl_run_test"
    )
    monkeypatch.setattr("services.api.app.ensure_sandbox_scope", lambda **kwargs: None)
    api_url = api_factory(runner=_FinalizeUnknownRunner())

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
        started = await client.post(
            "/api/v1/runs", headers=_headers(), json={"scenario_id": scenario_id}
        )
        assert started.status_code == 202, started.text
        # GET verifies the seal, so a successful wait also proves the route
        # resealed after appending the isolation metadata.
        run = await _wait_run(client, started.json()["run_id"])

    snapshot = run["config_snapshot"]
    assert snapshot["isolation"]["profile"] == "database"
    assert verify_snapshot_integrity(snapshot) is True


async def test_replay_prefers_snapshot_state_and_falls_back_for_legacy_runs(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    api_url = api_factory()
    marker_state = {**_initial_state(), "refund_case_id": "CASE-SNAPSHOT-MARKER"}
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
        source = await _start_run(client, scenario_id)
        assert source["config_snapshot"]["initial_state"] == _initial_state()
        assert (
            source["config_snapshot"]["expected_contract"]["expected_effect_count_for_this_arm"]
            == 1
        )

        # New-style source snapshots carry initial_state and expected_contract.
        started = await client.post(
            f"/api/v1/runs/{source['run_id']}/replay", headers=_headers(), json={}
        )
        assert started.status_code == 202, started.text
        manifest = started.json()["config_snapshot"]["replay_manifest"]
        assert manifest["replay"]["initial_state"] == _initial_state()
        assert "initial_state" in manifest["restored"]
        assert "fallbacks" not in manifest
        await _wait_run(client, started.json()["run_id"])

        # A source snapshot that predates these fields falls back to the scenario.
        legacy_run_id = _insert_terminal_run(scenario_id)
        legacy = await client.post(
            f"/api/v1/runs/{legacy_run_id}/replay", headers=_headers(), json={}
        )
        assert legacy.status_code == 202, legacy.text
        legacy_manifest = legacy.json()["config_snapshot"]["replay_manifest"]
        assert legacy_manifest["fallbacks"] == ["expected_contract", "initial_state"]
        assert "initial_state" not in legacy_manifest["restored"]
        assert legacy_manifest["replay"]["initial_state"] == _initial_state()
        await _wait_run(client, legacy.json()["run_id"])

        # When the snapshot carries a value, it wins over the current scenario.
        override_run_id = _insert_terminal_run(
            scenario_id, overrides={"initial_state": marker_state}
        )
        overridden = await client.post(
            f"/api/v1/runs/{override_run_id}/replay", headers=_headers(), json={}
        )
        assert overridden.status_code == 202, overridden.text
        overridden_manifest = overridden.json()["config_snapshot"]["replay_manifest"]
        assert overridden_manifest["replay"]["initial_state"] == marker_state
        assert "initial_state" in overridden_manifest["restored"]
        await _wait_run(client, overridden.json()["run_id"])


async def test_replay_of_replay_records_the_chain(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    from services.api.replay_manifest import verify_replay_snapshot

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
        source = await _start_run(client, scenario_id)
        assert source["config_snapshot"]["target_environment_profile"] == "local"
        assert "replay_chain" not in source["config_snapshot"]

        first = await client.post(
            f"/api/v1/runs/{source['run_id']}/replay", headers=_headers(), json={}
        )
        assert first.status_code == 202, first.text
        first_snapshot = first.json()["config_snapshot"]
        assert first_snapshot["replay_chain"] == {
            "root_run_id": source["run_id"],
            "depth": 1,
        }
        first_manifest = first_snapshot["replay_manifest"]
        assert first_manifest["chain"] == first_snapshot["replay_chain"]
        assert first_manifest["snapshot_sealed"] is True
        assert first_manifest["target"] == {
            "overridden": False,
            "source_ref": source["config_snapshot"]["target_ref"],
            "source_environment_profile": "local",
            "resolved_ref": source["config_snapshot"]["target_ref"],
            "resolved_environment_profile": "local",
            "environment_changed": False,
        }
        verify_replay_snapshot(first_snapshot)
        first_run = await _wait_run(client, first.json()["run_id"])

        second = await client.post(
            f"/api/v1/runs/{first_run['run_id']}/replay", headers=_headers(), json={}
        )
        assert second.status_code == 202, second.text
        second_snapshot = second.json()["config_snapshot"]
        assert second_snapshot["replay_chain"] == {
            "root_run_id": source["run_id"],
            "depth": 2,
        }
        assert second_snapshot["replay_manifest"]["chain"]["depth"] == 2
        verify_replay_snapshot(second_snapshot)
        await _wait_run(client, second.json()["run_id"])


async def test_replay_chain_depth_limit_and_malformed_metadata(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=20.0) as client:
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
        deep_run_id = _insert_terminal_run(
            scenario_id,
            overrides={
                "replay_chain": {"root_run_id": str(uuid.uuid4()), "depth": 3},
            },
        )
        rejected = await client.post(
            f"/api/v1/runs/{deep_run_id}/replay", headers=_headers(), json={}
        )
        assert rejected.status_code == 409
        assert "depth limit" in rejected.json()["message"]

        malformed_run_id = _insert_terminal_run(
            scenario_id,
            overrides={
                "replay_chain": {"root_run_id": "not-a-uuid", "depth": "three"},
            },
        )
        malformed = await client.post(
            f"/api/v1/runs/{malformed_run_id}/replay", headers=_headers(), json={}
        )
        assert malformed.status_code == 409
        assert "invalid replay chain" in malformed.json()["message"]


async def test_replay_target_override_records_environment_change(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    from services.api.replay_manifest import verify_replay_snapshot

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
        source_run_id = _insert_terminal_run(
            scenario_id,
            overrides={"target_environment_profile": "docker_compose"},
        )
        source = await client.get(f"/api/v1/runs/{source_run_id}", headers=_headers())
        assert source.status_code == 200, source.text
        source_target_ref = source.json()["config_snapshot"]["target_ref"]

        started = await client.post(
            f"/api/v1/runs/{source_run_id}/replay",
            headers=_headers(),
            json={"target_override": source_target_ref},
        )
        assert started.status_code == 202, started.text
        snapshot = started.json()["config_snapshot"]
        assert snapshot["target_environment_profile"] == "local"
        target = snapshot["replay_manifest"]["target"]
        assert target["overridden"] is True
        assert target["source_ref"] == source_target_ref
        assert target["source_environment_profile"] == "docker_compose"
        assert target["resolved_ref"] == source_target_ref
        assert target["resolved_environment_profile"] == "local"
        assert target["environment_changed"] is True
        verify_replay_snapshot(snapshot)
        await _wait_run(client, started.json()["run_id"])

        same_profile_run_id = _insert_terminal_run(scenario_id)
        same_profile = await client.post(
            f"/api/v1/runs/{same_profile_run_id}/replay",
            headers=_headers(),
            json={"target_override": source_target_ref},
        )
        assert same_profile.status_code == 202, same_profile.text
        same_profile_target = same_profile.json()["config_snapshot"]["replay_manifest"]["target"]
        assert same_profile_target["environment_changed"] is False
        await _wait_run(client, same_profile.json()["run_id"])


async def test_replay_rejects_a_non_local_or_missing_target(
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

        # A target that no longer exists is not a registered local sandbox.
        missing_target_run = _insert_terminal_run(
            scenario_id, overrides={"target_ref": str(uuid.uuid4())}
        )
        missing = await client.post(
            f"/api/v1/runs/{missing_target_run}/replay", headers=_headers(), json={}
        )
        assert missing.status_code == 403, missing.text
        assert "registered local sandbox" in missing.json()["message"]

        # A target moved off the local profiles is rejected too.
        with psycopg.connect(CONTROL_URL) as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT project_id FROM control.scenarios WHERE id = %s",
                (scenario_id,),
            )
            row = cur.fetchone()
            assert row is not None
            project_id = str(row[0])
        target = await client.post(
            "/api/v1/targets",
            headers=_headers(),
            json={
                "project_id": project_id,
                "name": "staging-target",
                "endpoint": gate1_services["mcp_url"],
                "protocol_profile": "mcp-http-2026-07-28",
            },
        )
        assert target.status_code == 201, target.text
        target_id = target.json()["id"]
        with psycopg.connect(CONTROL_URL) as conn, conn.cursor() as cur:
            cur.execute(
                "UPDATE control.targets SET environment_profile = 'approved_staging' WHERE id = %s",
                (target_id,),
            )
        staged_run = _insert_terminal_run(scenario_id, overrides={"target_ref": target_id})
        staged = await client.post(f"/api/v1/runs/{staged_run}/replay", headers=_headers(), json={})
        assert staged.status_code == 403, staged.text
        assert "registered local sandbox" in staged.json()["message"]


async def test_replay_can_require_a_sealed_source(
    api_factory: Any, gate1_services: dict[str, Any], monkeypatch: Any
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
        unsealed_run_id = _insert_terminal_run(scenario_id)

        monkeypatch.setenv("ASL_REQUIRE_SEALED_REPLAY", "1")
        rejected = await client.post(
            f"/api/v1/runs/{unsealed_run_id}/replay", headers=_headers(), json={}
        )
        assert rejected.status_code == 409
        assert "not sealed" in rejected.json()["message"]

        monkeypatch.delenv("ASL_REQUIRE_SEALED_REPLAY", raising=False)
        accepted = await client.post(
            f"/api/v1/runs/{unsealed_run_id}/replay", headers=_headers(), json={}
        )
        assert accepted.status_code == 202, accepted.text
        accepted_snapshot = accepted.json()["config_snapshot"]
        assert accepted_snapshot["replay_manifest"]["snapshot_sealed"] is False
        await _wait_run(client, accepted.json()["run_id"])

        sealed_source = await _start_run(client, scenario_id)
        monkeypatch.setenv("ASL_REQUIRE_SEALED_REPLAY", "1")
        sealed_replay = await client.post(
            f"/api/v1/runs/{sealed_source['run_id']}/replay", headers=_headers(), json={}
        )
        assert sealed_replay.status_code == 202, sealed_replay.text
        assert sealed_replay.json()["config_snapshot"]["replay_manifest"]["snapshot_sealed"] is True
        await _wait_run(client, sealed_replay.json()["run_id"])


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
