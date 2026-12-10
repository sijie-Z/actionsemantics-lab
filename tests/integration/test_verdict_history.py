"""The verdict-history endpoint returns append-only versions in order."""

from __future__ import annotations

import os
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


def _create_run(api_url: str, mcp_url: str) -> str:
    with httpx2.Client(base_url=api_url, headers=_HEADERS, timeout=20.0) as client:
        project = client.post("/api/v1/projects", json={"name": f"verdict-{uuid.uuid4().hex[:8]}"})
        assert project.status_code == 201, project.text
        target = client.post(
            "/api/v1/targets",
            json={
                "project_id": project.json()["id"],
                "name": "verdict-target",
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
                "name": f"verdict-{uuid.uuid4().hex[:8]}",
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
                "fault_plan": [],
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
        started = client.post("/api/v1/runs", json={"scenario_id": scenario.json()["id"]})
        assert started.status_code == 202, started.text
        return str(started.json()["run_id"])


def _insert_verdict(run_id: str, version: int, status: str, reason: str) -> None:
    url = os.environ["DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://")
    with psycopg.connect(url) as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "INSERT INTO control.run_verdicts "
            "(run_id, version, status, reason, event_watermark) "
            "VALUES (%s, %s, %s, %s, %s)",
            (run_id, version, status, reason, version),
        )


def test_verdict_history_lists_versions_in_order(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    api_url = api_factory()
    run_id = _create_run(api_url, gate1_services["mcp_url"])
    _insert_verdict(run_id, 1, "UNKNOWN", "finalize")
    _insert_verdict(run_id, 2, "PASS", "finalize")

    with httpx2.Client(base_url=api_url, headers=_HEADERS, timeout=10.0) as client:
        response = client.get(f"/api/v1/runs/{run_id}/verdicts")
    assert response.status_code == 200, response.text
    versions = response.json()
    assert [row["version"] for row in versions] == [1, 2]
    assert [row["status"] for row in versions] == ["UNKNOWN", "PASS"]
    assert versions[0]["verdict_id"]
    assert versions[1]["supersedes_verdict_id"] is None
    assert {"issued_at", "event_watermark", "contract_hash"} <= set(versions[0])


def test_verdict_history_requires_auth_and_known_run(api_factory: Any) -> None:
    api_url = api_factory()
    with httpx2.Client(base_url=api_url, timeout=10.0) as client:
        missing = client.get(f"/api/v1/runs/{uuid.uuid4()}/verdicts")
        unknown = client.get(f"/api/v1/runs/{uuid.uuid4()}/verdicts", headers=_HEADERS)
    assert missing.status_code == 401
    assert unknown.status_code == 404
