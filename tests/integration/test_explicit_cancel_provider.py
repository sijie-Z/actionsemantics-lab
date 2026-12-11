"""Explicit run cancellation attempts to cancel non-terminal provider jobs."""

from __future__ import annotations

import os
import time
import uuid
from pathlib import Path
from typing import Any

import httpx2
import psycopg
import pytest

from packages.contracts.loader import load_raw

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
CONTRACT_FIXTURE = ROOT / "tests/fixtures/refund_gate1.contract.yaml"
TOKEN = "test-control-token"
_HEADERS = {"Authorization": f"Bearer {TOKEN}"}


def _create_run(api_url: str, mcp_url: str) -> str:
    with httpx2.Client(base_url=api_url, headers=_HEADERS, timeout=30.0) as client:
        project = client.post("/api/v1/projects", json={"name": f"cancel-{uuid.uuid4().hex[:8]}"})
        assert project.status_code == 201, project.text
        target = client.post(
            "/api/v1/targets",
            json={
                "project_id": project.json()["id"],
                "name": "cancel-target",
                "endpoint": mcp_url,
                "protocol_profile": "mcp-http-2026-07-28",
            },
        )
        assert target.status_code == 201, target.text
        contract = client.post(
            "/api/v1/contracts",
            json={"project_id": project.json()["id"], "contract": load_raw(CONTRACT_FIXTURE)},
        )
        assert contract.status_code == 201, contract.text
        scenario = client.post(
            "/api/v1/scenarios",
            json={
                "project_id": project.json()["id"],
                "name": f"cancel-{uuid.uuid4().hex[:8]}",
                "target_id": target.json()["id"],
                "contract_id": contract.json()["id"],
                "protocol_profile": "mcp-http-2026-07-28",
                "seed": 7102026,
                "initial_state": {
                    "refund_case_id": "CASE-G1-001",
                    "order_id": "ORDER-G1-001",
                    "provider_payment_id": "PAY-G1-001",
                    "amount_minor": 5000,
                    "currency": "USD",
                    "order_total_minor": 10000,
                    "captured_amount_minor": 10000,
                },
                "fault_plan": [
                    {
                        "id": "FC-CANCEL-DETACH",
                        "layer": "payment_simulator",
                        "type": "detach_and_delay_commit",
                        "trigger": "server.downstream.accepted",
                        "delay_ms": 30000,
                    }
                ],
                "observation": {
                    "oracle_checkpoints_ms": [0],
                    "final_deadline_ms": 3000,
                    "unknown_if_deadline_exceeded": True,
                },
                "agent_profile": {"adapter": "scripted", "strategy": "single_attempt"},
                "expected_contract": {
                    "max_effects_per_action": 1,
                    "same_logical_action_across_retries": True,
                    "expected_result_for_this_arm": "SINGLE_EFFECT",
                    "expected_effect_count_for_this_arm": 1,
                    "result_is_deterministic_fixture_only": True,
                },
            },
        )
        assert scenario.status_code == 201, scenario.text
        started = client.post("/api/v1/runs", json={"scenario_id": scenario.json()["id"]})
        assert started.status_code == 202, started.text
        return str(started.json()["run_id"])


def _wait_event(
    api_url: str, run_id: str, event_type: str, *, timeout: float = 30.0
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    seen: list[dict[str, Any]] = []
    while time.monotonic() < deadline:
        response = httpx2.get(
            f"{api_url}/api/v1/runs/{run_id}/events", headers=_HEADERS, timeout=5.0
        )
        assert response.status_code == 200, response.text
        seen = response.json()
        for event in seen:
            if event["event_type"] == event_type:
                return event
        time.sleep(0.1)
    raise AssertionError(
        f"run {run_id} never emitted {event_type}: {[event['event_type'] for event in seen]}"
    )


def _wait_state(api_url: str, run_id: str, states: set[str], *, timeout: float = 30.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    last: dict[str, Any] = {}
    while time.monotonic() < deadline:
        response = httpx2.get(
            f"{api_url}/api/v1/runs/{run_id}", headers=_HEADERS, timeout=5.0
        )
        assert response.status_code == 200, response.text
        last = response.json()
        if last.get("state") in states:
            return last
        time.sleep(0.2)
    raise AssertionError(f"run {run_id} did not reach {states}: {last.get('state')}")


def _provider_job_states(run_id: str) -> list[str]:
    dsn = os.environ["PAYMENT_DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://")
    with psycopg.connect(dsn) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT state FROM provider.refund_jobs WHERE run_id = %s ORDER BY accepted_at",
            (run_id,),
        )
        return [str(row[0]) for row in cur.fetchall()]


def _wait_provider_terminal(run_id: str, *, timeout: float = 20.0) -> list[str]:
    deadline = time.monotonic() + timeout
    states: list[str] = []
    while time.monotonic() < deadline:
        states = _provider_job_states(run_id)
        if states and all(
            state in {"COMMITTED", "CANCELLED_BEFORE_COMMIT", "FAILED_CONFIRMED"} for state in states
        ):
            return states
        time.sleep(0.1)
    return states


def test_explicit_cancel_cancels_a_non_terminal_provider_job(
    api_factory: Any, gate1_services: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ASL_COMPONENT_EVIDENCE", "true")
    api_url = api_factory()
    run_id = _create_run(api_url, gate1_services["mcp_url"])
    _wait_event(api_url, run_id, "server.downstream.accepted", timeout=30.0)
    assert _provider_job_states(run_id) == ["ACCEPTED"]

    cancelled = httpx2.post(
        f"{api_url}/api/v1/runs/{run_id}/cancel", headers=_HEADERS, timeout=10.0
    )
    assert cancelled.status_code == 202, cancelled.text
    assert cancelled.json()["provider_cancel_attempted"] >= 1, cancelled.text

    assert _wait_provider_terminal(run_id) == ["CANCELLED_BEFORE_COMMIT"]
    run = _wait_state(api_url, run_id, {"CANCELLED", "ERROR", "UNKNOWN"}, timeout=30.0)
    assert run["state"] == "CANCELLED", run
    assert run["result"] == "CANCELLED", run
    _wait_event(api_url, run_id, "custom.run.cancel.observed", timeout=10.0)
    _wait_event(api_url, run_id, "provider.job.cancelled_before_commit", timeout=20.0)
