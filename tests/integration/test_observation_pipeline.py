"""Scenario observation settings are normalized at the API and executed as stored."""

from __future__ import annotations

import os
import time
import uuid
from pathlib import Path
from typing import Any

import httpx2
import psycopg

from packages.contracts.loader import load_raw

ROOT = Path(__file__).resolve().parents[2]
CONTRACT_FIXTURE = ROOT / "tests/fixtures/refund_gate1.contract.yaml"
TOKEN = "test-control-token"
_HEADERS = {"Authorization": f"Bearer {TOKEN}"}


def _project_target_contract(
    client: httpx2.Client, prefix: str, mcp_url: str
) -> tuple[str, str, str]:
    project = client.post("/api/v1/projects", json={"name": f"{prefix}-{uuid.uuid4().hex[:8]}"})
    assert project.status_code == 201, project.text
    target = client.post(
        "/api/v1/targets",
        json={
            "project_id": project.json()["id"],
            "name": "observation-target",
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
    return project.json()["id"], target.json()["id"], contract.json()["id"]


def _scenario_body(
    project_id: str,
    target_id: str,
    contract_id: str,
    *,
    checkpoints: list[int],
    unknown: bool = True,
) -> dict[str, Any]:
    return {
        "project_id": project_id,
        "name": f"observation-{uuid.uuid4().hex[:8]}",
        "target_id": target_id,
        "contract_id": contract_id,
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
        "fault_plan": [],
        "observation": {
            "oracle_checkpoints_ms": checkpoints,
            "final_deadline_ms": 5000,
            "unknown_if_deadline_exceeded": unknown,
        },
        "agent_profile": {"adapter": "scripted", "strategy": "single_attempt"},
        "expected_contract": {
            "max_effects_per_action": 1,
            "same_logical_action_across_retries": True,
            "expected_result_for_this_arm": "SINGLE_EFFECT",
            "expected_effect_count_for_this_arm": 1,
            "result_is_deterministic_fixture_only": True,
        },
    }


def test_observation_is_canonical_in_storage_snapshot_and_execution(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    api_url = api_factory()
    with httpx2.Client(base_url=api_url, headers=_HEADERS, timeout=30.0) as client:
        project_id, target_id, contract_id = _project_target_contract(
            client, "observation", gate1_services["mcp_url"]
        )
        created = client.post(
            "/api/v1/scenarios",
            json=_scenario_body(
                project_id,
                target_id,
                contract_id,
                checkpoints=[500, 0, 500],
            ),
        )
        assert created.status_code == 201, created.text
        scenario_id = created.json()["id"]

        stored = client.get(f"/api/v1/scenarios/{scenario_id}")
        assert stored.status_code == 200, stored.text
        assert stored.json()["observation"]["oracle_checkpoints_ms"] == [0, 500]

        started = client.post("/api/v1/runs", json={"scenario_id": scenario_id})
        assert started.status_code == 202, started.text
        run_id = started.json()["run_id"]

        deadline = time.monotonic() + 90.0
        run: dict[str, Any] = {}
        while time.monotonic() < deadline:
            run = client.get(f"/api/v1/runs/{run_id}").json()
            if run.get("state") in {"COMPLETED", "ERROR", "CANCELLED", "UNKNOWN"} and run.get(
                "result"
            ):
                break
            time.sleep(0.25)
        assert run.get("state") in {"COMPLETED", "ERROR", "CANCELLED", "UNKNOWN"}, run
        assert run["config_snapshot"]["observation"]["oracle_checkpoints_ms"] == [0, 500]

    control_url = os.environ["DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://")
    with psycopg.connect(control_url) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT checkpoint FROM control.oracle_snapshots WHERE run_id = %s "
            "ORDER BY observed_at, checkpoint",
            (run_id,),
        )
        checkpoints = [row[0] for row in cur.fetchall()]

    labels = [item for item in checkpoints if item.startswith("observation.checkpoint.")]
    assert sorted(labels) == ["observation.checkpoint.0ms", "observation.checkpoint.500ms"]


def test_api_rejects_false_unknown_on_deadline(api_factory: Any) -> None:
    api_url = api_factory()
    with httpx2.Client(base_url=api_url, headers=_HEADERS, timeout=20.0) as client:
        project_id, target_id, contract_id = _project_target_contract(
            client, "observation-reject", "http://127.0.0.1:9/mcp"
        )
        response = client.post(
            "/api/v1/scenarios",
            json=_scenario_body(
                project_id,
                target_id,
                contract_id,
                checkpoints=[0],
                unknown=False,
            ),
        )
    assert response.status_code == 422, response.text
    assert "must be true" in response.text
