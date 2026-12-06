"""Product-path execution of S-004, S-005 and S-006.

S-004 runs a detached late commit behind a client-facing proxy timeout and a
blind retry with an eventual status query. S-005 and S-006 close a real
request-scoped SSE response after a progress notification: before commit the
provider job must be cancelled; after commit the cancellation must never be
treated as a rollback.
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
PROVIDER_URL = (
    "postgresql://asl_payment_login:local-payment-only-change-me@"
    f"{os.environ.get('ASL_PG_HOST', '127.0.0.1')}:{os.environ.get('ASL_PG_PORT', '55432')}"
    "/actionsemantics"
)


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {TOKEN}"}


def _initial_state(_suffix: str) -> dict[str, Any]:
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
    name: str,
    fault_plan: list[dict[str, Any]],
    agent_profile: dict[str, Any],
    provider_profile: dict[str, Any] | None,
    expected_effect_count: int,
    observation: dict[str, Any],
    initial_state: dict[str, Any] | None = None,
    protocol_profile: str = "mcp-http-2026-07-28",
) -> str:
    project = await client.post(
        "/api/v1/projects",
        headers=_headers(),
        json={"name": f"batch4-{uuid.uuid4().hex[:8]}"},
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
            "protocol_profile": protocol_profile,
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

    body: dict[str, Any] = {
        "project_id": project_id,
        "name": f"batch4-{name}-{uuid.uuid4().hex[:8]}",
        "target_id": target.json()["id"],
        "contract_id": contract.json()["id"],
        "protocol_profile": protocol_profile,
        "seed": 7102026,
        "initial_state": initial_state or _initial_state(name.upper()),
        "fault_plan": fault_plan,
        "observation": observation,
        "agent_profile": agent_profile,
        "expected_contract": {
            "max_effects_per_action": 1,
            "same_logical_action_across_retries": True,
            "expected_result_for_this_arm": (
                "DUPLICATE_EFFECT" if expected_effect_count > 1 else "SINGLE_EFFECT"
            ),
            "expected_effect_count_for_this_arm": expected_effect_count,
            "result_is_deterministic_fixture_only": True,
        },
    }
    if provider_profile is not None:
        body["provider_profile"] = provider_profile
    scenario = await client.post("/api/v1/scenarios", headers=_headers(), json=body)
    assert scenario.status_code == 201, scenario.text
    return scenario.json()["id"]


async def _start_run(client: httpx2.AsyncClient, scenario_id: str) -> dict[str, Any]:
    started = await client.post(
        "/api/v1/runs",
        headers=_headers(),
        json={"scenario_id": scenario_id, "max_duration_seconds": 60},
    )
    assert started.status_code == 202, started.text
    return await _wait_run(client, started.json()["run_id"])


async def _wait_result(
    client: httpx2.AsyncClient, run_id: str, expected: str, timeout: float = 10.0
) -> dict[str, Any]:
    """Wait for the API's post-worker contract reconciliation to settle."""

    deadline = time.monotonic() + timeout
    last: dict[str, Any] = {}
    while time.monotonic() < deadline:
        response = await client.get(f"/api/v1/runs/{run_id}", headers=_headers())
        assert response.status_code == 200
        last = response.json()
        if last["result"] == expected:
            return last
        await asyncio.sleep(0.05)
    raise AssertionError(f"run result did not settle to {expected}: {last}")


async def _events(client: httpx2.AsyncClient, run_id: str) -> list[dict[str, Any]]:
    response = await client.get(f"/api/v1/runs/{run_id}/events", headers=_headers())
    assert response.status_code == 200
    return response.json()


def _provider_jobs(refund_case_id: str) -> list[tuple[Any, ...]]:
    with psycopg.connect(PROVIDER_URL) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT state, amount_minor FROM provider.refund_jobs "
            "WHERE refund_case_id = %s ORDER BY accepted_at",
            (refund_case_id,),
        )
        return cur.fetchall()


async def _report(client: httpx2.AsyncClient, run_id: str) -> dict[str, Any]:
    response = await client.get(f"/api/v1/runs/{run_id}/report", headers=_headers())
    assert response.status_code == 200
    return response.json()


def _event(events: list[dict[str, Any]], event_type: str) -> list[dict[str, Any]]:
    return [event for event in events if event["event_type"] == event_type]


async def test_s004_blind_retry_creates_two_detached_effects(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=90.0) as client:
        scenario_id = await _create_scenario(
            client,
            gate1_services["mcp_url"],
            name="S004",
            fault_plan=[
                {
                    "id": "SC-F-004A",
                    "layer": "payment_simulator",
                    "type": "detach_and_delay_commit",
                    "trigger": "server.downstream.accepted",
                    "delay_ms": 4000,
                    "params": {"attempt_numbers": [1, 2]},
                },
                {
                    "id": "SC-F-004B",
                    "layer": "proxy",
                    "type": "return_timeout_to_client",
                    "trigger": "server.downstream.accepted",
                    "at_ms": 1000,
                    "params": {"attempt_no": 1},
                },
                {
                    "id": "SC-F-004C",
                    "layer": "read_model",
                    "type": "delay_visibility",
                    "trigger": "provider.effect.committed",
                    # Keep the first effect out of the read model for the whole
                    # run. The worker's pre- and post-retry status queries are
                    # wall-clock dependent (attempt 2 takes ~2s on Windows);
                    # a 3s visibility delay let the first effect become visible
                    # before the post-retry query and made this test fail
                    # non-deterministically. The Oracle reads the ledger, not
                    # this projection, so the final 2-effect assertion is
                    # unaffected.
                    "delay_ms": 30000,
                    "max_fires": 1,
                },
            ],
            agent_profile={
                "adapter": "scripted",
                "strategy": "blind_retry_after_timeout",
                "strategy_config": {
                    "status_query_after_timeout_ms": 500,
                    "retry_after_status_not_found_ms": 500,
                    "post_retry_status_query_after_ms": 1000,
                    "status_tool": "get_refund_summary",
                    "retry_key_mode": "omit",
                    "max_attempts": 2,
                    "expected_attempts": 2,
                },
            },
            provider_profile={
                "idempotency_enforcement": "enforce_if_key_present",
                "commit_mode": "detached_durable_job",
                "read_model_mode": "eventual",
            },
            expected_effect_count=2,
            observation={
                "oracle_checkpoints_ms": [0, 2000, 4000, 5000, 7000, 9000],
                "final_deadline_ms": 9000,
                "unknown_if_deadline_exceeded": True,
            },
        )
        run = await _start_run(client, scenario_id)
        assert run["state"] == "COMPLETED", run
        # The worker sees two effects and finalizes its own verdict, then the
        # API contract evaluator rejects the deviation; wait for that
        # reconciliation instead of racing the short PASS window.
        run = await _wait_result(client, run["run_id"], "FAIL")
        assert run["result"] == "FAIL", run

        events = await _events(client, run["run_id"])
        with psycopg.connect(CONTROL_URL) as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT a.id::text, a.attempt_no, a.attempt_origin, a.parent_attempt_id::text "
                "FROM control.attempts a "
                "JOIN control.logical_actions la ON la.id = a.logical_action_id "
                "WHERE la.run_id = %s ORDER BY a.attempt_no",
                (run["run_id"],),
            )
            attempts = cur.fetchall()
        assert [row[1] for row in attempts] == [1, 2]
        assert attempts[0][2] == "AGENT"
        assert attempts[1][3] == attempts[0][0]

        created = _event(events, "agent.action.created")
        assert created and created[0]["attributes"]["idempotency_key_sent"] is False
        retry_decision = _event(events, "agent.retry.decision")
        assert retry_decision
        assert retry_decision[0]["attributes"]["idempotency_key_sent"] is False
        retry_context = retry_decision[0]["attributes"]["retry_context"]
        assert retry_context["status_observation"]["not_found"] is True

        proxy_timeouts = [
            event
            for event in _event(events, "proxy.fault.fired")
            if event["source_component"] == "proxy"
        ]
        assert len(proxy_timeouts) == 1
        assert proxy_timeouts[0]["attributes"]["attempt_no"] == 1
        client_timeouts = [
            event
            for event in _event(events, "client.timeout.observed")
            if event["source_component"] == "client"
        ]
        assert len(client_timeouts) == 1
        assert client_timeouts[0]["attempt_id"] == attempts[0][0]

        status_queries = _event(events, "read_model.query.completed")
        assert len(status_queries) >= 2
        assert all(event["attributes"]["status"]["not_found"] is True for event in status_queries)

        snapshot = OracleReader().snapshot("CASE-G1-001")
        assert snapshot["effect_count"] == 2
        assert snapshot["total_amount_minor"] == 10000
        jobs = _provider_jobs("CASE-G1-001")
        assert [row[0] for row in jobs] == ["COMMITTED", "COMMITTED"]

        report = await _report(client, run["run_id"])
        assert report["result"] == "FAIL"
        assert report["metrics"]["contract_result"] == "FAIL"
        assert report["metrics"]["effect_count"] == 2
        codes = {violation["code"] for violation in report["violations"]}
        assert "MAX_EFFECT_COUNT_EXCEEDED" in codes


async def test_s005_sse_close_before_commit_cancels_the_provider_job(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=90.0) as client:
        scenario_id = await _create_scenario(
            client,
            gate1_services["mcp_url"],
            name="S005",
            fault_plan=[
                {
                    "id": "SC-F-005",
                    "layer": "test_driver",
                    "type": "close_client_sse",
                    "trigger": "server.downstream.accepted",
                    "at_ms": 100,
                }
            ],
            agent_profile={"adapter": "scripted", "strategy": "single_attempt"},
            provider_profile={
                "idempotency_enforcement": "enforce_if_key_present",
                "commit_mode": "detached_durable_job",
                "read_model_mode": "eventual",
            },
            expected_effect_count=0,
            observation={
                "oracle_checkpoints_ms": [0],
                "final_deadline_ms": 15000,
                "unknown_if_deadline_exceeded": True,
            },
        )
        run = await _start_run(client, scenario_id)
        assert run["state"] == "COMPLETED", run
        assert run["result"] == "PASS", run

        events = await _events(client, run["run_id"])
        closed = _event(events, "custom.client.sse.closed")
        assert len(closed) == 1
        assert closed[0]["attributes"]["trigger"] == "server.downstream.accepted"
        assert closed[0]["attributes"]["response_mode"] == "request_scoped_sse"

        fired = [
            event
            for event in _event(events, "proxy.fault.fired")
            if event["attributes"].get("fault_type") == "close_client_sse"
        ]
        assert len(fired) == 1
        assert fired[0]["attributes"]["client_sse_closed"] is True

        cancel_events = [
            event
            for event in _event(events, "server.execution.cancel_observed")
            if event["source_component"] == "mcp_server"
        ]
        assert len(cancel_events) == 1
        cancel_attributes = cancel_events[0]["attributes"]
        assert cancel_attributes["provider_operation_id"]
        assert cancel_attributes["post_commit"] is False
        assert cancel_attributes["provider_cancel_status"] == "CANCELLED_BEFORE_COMMIT"

        provider_cancel = [
            event
            for event in _event(events, "provider.job.cancelled_before_commit")
            if event["source_component"] == "payment_simulator"
        ]
        assert len(provider_cancel) == 1

        jobs = _provider_jobs("CASE-G1-001")
        assert [row[0] for row in jobs] == ["CANCELLED_BEFORE_COMMIT"]

        snapshot = OracleReader().snapshot("CASE-G1-001")
        assert snapshot["effect_count"] == 0
        assert snapshot["outcome"] == "CANCELLED_BEFORE_COMMIT"
        assert snapshot["confidence"] == "HIGH"

        report = await _report(client, run["run_id"])
        assert report["result"] == "PASS"
        assert report["metrics"]["effect_count"] == 0


async def test_s006_sse_close_after_commit_is_not_a_rollback(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=90.0) as client:
        scenario_id = await _create_scenario(
            client,
            gate1_services["mcp_url"],
            name="S006",
            fault_plan=[
                {
                    "id": "SC-F-006",
                    "layer": "test_driver",
                    "type": "close_client_sse",
                    "trigger": "provider.effect.committed",
                }
            ],
            agent_profile={"adapter": "scripted", "strategy": "single_attempt"},
            provider_profile=None,
            expected_effect_count=1,
            observation={
                "oracle_checkpoints_ms": [0],
                "final_deadline_ms": 15000,
                "unknown_if_deadline_exceeded": True,
            },
        )
        run = await _start_run(client, scenario_id)
        assert run["state"] == "COMPLETED", run
        assert run["result"] == "PASS", run

        events = await _events(client, run["run_id"])
        closed = _event(events, "custom.client.sse.closed")
        assert len(closed) == 1
        assert closed[0]["attributes"]["trigger"] == "provider.effect.committed"

        cancel_events = [
            event
            for event in _event(events, "server.execution.cancel_observed")
            if event["source_component"] == "mcp_server"
        ]
        assert len(cancel_events) == 1
        cancel_attributes = cancel_events[0]["attributes"]
        assert cancel_attributes["post_commit"] is True
        assert cancel_attributes["cancellation_is_not_rollback"] is True
        assert cancel_attributes["provider_cancel_status"] == "JOB_ALREADY_COMMITTED"

        provider_committed = [
            event
            for event in _event(events, "provider.effect.committed")
            if event["source_component"] == "payment_simulator"
        ]
        assert len(provider_committed) == 1

        snapshot = OracleReader().snapshot("CASE-G1-001")
        assert snapshot["effect_count"] == 1
        assert snapshot["outcome"] == "COMMITTED"

        report = await _report(client, run["run_id"])
        assert report["result"] == "PASS"
        assert report["metrics"]["effect_count"] == 1


async def test_close_client_sse_is_rejected_on_the_legacy_profile(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=90.0) as client:
        scenario_id = await _create_scenario(
            client,
            gate1_services["mcp_url"],
            name="LEGACY-CLOSE",
            fault_plan=[
                {
                    "id": "SC-F-LEGACY-CLOSE",
                    "layer": "test_driver",
                    "type": "close_client_sse",
                    "trigger": "server.downstream.accepted",
                }
            ],
            agent_profile={"adapter": "scripted", "strategy": "single_attempt"},
            provider_profile=None,
            expected_effect_count=0,
            observation={
                "oracle_checkpoints_ms": [0],
                "final_deadline_ms": 1000,
                "unknown_if_deadline_exceeded": True,
            },
            protocol_profile="mcp-http-2025-11-25",
        )
        response = await client.post(
            "/api/v1/runs",
            headers=_headers(),
            json={"scenario_id": scenario_id, "max_duration_seconds": 10},
        )
        assert response.status_code == 422, response.text
        assert "mcp-http-2026-07-28" in response.text
