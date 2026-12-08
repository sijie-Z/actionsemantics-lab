"""FR-028 partial commit: backend effect exists but local response is lost."""

from __future__ import annotations

import asyncio
import time
import uuid
from pathlib import Path
from typing import Any

import httpx2
import pytest

from packages.contracts.loader import load_raw
from services.oracle.reader import OracleReader

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
TOKEN = "test-control-token"


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {TOKEN}"}


async def _wait_run(client: httpx2.AsyncClient, run_id: str) -> dict[str, Any]:
    deadline = time.monotonic() + 20
    last: dict[str, Any] = {}
    while time.monotonic() < deadline:
        response = await client.get(f"/api/v1/runs/{run_id}", headers=_headers())
        assert response.status_code == 200
        last = response.json()
        if last["state"] in {"COMPLETED", "FAILED", "ERROR", "CANCELLED", "UNKNOWN"}:
            return last
        await asyncio.sleep(0.1)
    raise AssertionError(f"run did not finish: {last}")


async def test_crash_after_backend_success_is_unknown_not_pass(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=30.0) as client:
        project = await client.post(
            "/api/v1/projects",
            headers=_headers(),
            json={"name": f"partial-commit-{uuid.uuid4().hex[:8]}"},
        )
        project_id = project.json()["id"]
        target = await client.post(
            "/api/v1/targets",
            headers=_headers(),
            json={
                "project_id": project_id,
                "name": "local-refund",
                "endpoint": gate1_services["mcp_url"],
                "protocol_profile": "mcp-http-2026-07-28",
            },
        )
        contract = await client.post(
            "/api/v1/contracts",
            headers=_headers(),
            json={
                "project_id": project_id,
                "contract": load_raw(ROOT / "tests/fixtures/refund_gate1.contract.yaml"),
            },
        )
        scenario = await client.post(
            "/api/v1/scenarios",
            headers=_headers(),
            json={
                "project_id": project_id,
                "name": f"partial-commit-{uuid.uuid4().hex[:8]}",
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
                        "id": "FC-PARTIAL-COMMIT",
                        "layer": "reference_server",
                        "type": "crash_after_backend_success_before_response_record",
                        "trigger": "provider.effect.committed",
                    }
                ],
                "observation": {
                    "oracle_checkpoints_ms": [0],
                    "final_deadline_ms": 15000,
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
        started = await client.post(
            "/api/v1/runs",
            headers=_headers(),
            json={"scenario_id": scenario.json()["id"]},
        )
        assert started.status_code == 202, started.text
        run = await _wait_run(client, started.json()["run_id"])

        assert run["state"] == "ERROR"
        assert run["result"] == "UNKNOWN"
        assert run["error_code"] == "CRASH_AFTER_BACKEND_SUCCESS"
        assert run["result"] not in {"PASS", "FAIL"}

        events = (
            await client.get(f"/api/v1/runs/{run['run_id']}/events", headers=_headers())
        ).json()
        event_types = [event["event_type"] for event in events]
        assert "provider.effect.committed" in event_types
        assert "custom.worker.crash_after_backend_success" in event_types
        assert event_types[-1] == "run.finalized"
        finalized = events[-1]
        assert finalized["attributes"]["run_result"] == "UNKNOWN"
        assert finalized["attributes"]["reason"] == (
            "crash_after_backend_success_before_response_record"
        )

        report = (
            await client.get(f"/api/v1/runs/{run['run_id']}/report", headers=_headers())
        ).json()
        assert report["result"] == "UNKNOWN"
        assert report["result"] not in {"PASS", "FAIL"}
        assert report["oracle_verdict"]["final_effect_count"] == 1
        assert report["oracle_verdict"]["outcome"] == "COMMITTED"

    assert OracleReader().snapshot("CASE-G1-001")["effect_count"] == 1
