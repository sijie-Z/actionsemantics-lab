"""Gate 5 Control API end-to-end tests."""

from __future__ import annotations

import asyncio
import copy
import json
import os
import subprocess
import sys
import time
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import httpx2
import pytest
from jsonschema import Draft202012Validator

from packages.contracts.loader import load_raw
from services.oracle.reader import OracleReader

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
REPORT_SCHEMA = json.loads((ROOT / "docs/04_api/report.schema.json").read_text(encoding="utf-8"))
TOKEN = "test-control-token"


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {TOKEN}"}


async def _wait_run(
    client: httpx2.AsyncClient, run_id: str, timeout: float = 12.0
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


def _scenario_body(
    project_id: str,
    target_id: str,
    contract_row_id: str,
) -> dict[str, Any]:
    return {
        "project_id": project_id,
        "name": f"gate5-refund-{uuid.uuid4().hex[:8]}",
        "target_id": target_id,
        "contract_id": contract_row_id,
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
    }


async def test_auth_health_docs_and_crud(api_factory: Any, gate1_services: dict[str, Any]) -> None:
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=10.0) as client:
        health = await client.get("/health")
        assert health.status_code == 200
        assert "token" not in health.text.lower()
        assert (await client.get("/api/v1/projects")).status_code == 401
        assert (
            await client.get("/api/v1/projects", headers={"Authorization": "Bearer wrong"})
        ).status_code == 401
        assert (await client.get("/docs")).status_code == 404
        assert (await client.get("/openapi.json")).status_code == 404

        project = await client.post(
            "/api/v1/projects",
            headers=_headers(),
            json={"name": f"gate5-{uuid.uuid4().hex[:8]}"},
        )
        assert project.status_code == 201
        project_id = project.json()["id"]

        rejected = await client.post(
            "/api/v1/targets",
            headers=_headers(),
            json={
                "project_id": project_id,
                "name": "remote",
                "endpoint": "http://example.com/mcp",
                "protocol_profile": "mcp-http-2026-07-28",
            },
        )
        assert rejected.status_code == 400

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
        assert target.status_code == 201
        target_id = target.json()["id"]

        contract_raw = load_raw(ROOT / "tests/fixtures/refund_gate1.contract.yaml")
        contract = await client.post(
            "/api/v1/contracts",
            headers=_headers(),
            json={"project_id": project_id, "contract": contract_raw},
        )
        assert contract.status_code == 201, contract.text
        contract_row_id = contract.json()["id"]

        changed = copy.deepcopy(contract_raw)
        changed["description"] = "different content for the same version"
        conflict = await client.post(
            "/api/v1/contracts",
            headers=_headers(),
            json={"project_id": project_id, "contract": changed},
        )
        assert conflict.status_code == 409

        scenario = await client.post(
            "/api/v1/scenarios",
            headers=_headers(),
            json=_scenario_body(project_id, target_id, contract_row_id),
        )
        assert scenario.status_code == 201, scenario.text
        scenario_row_id = scenario.json()["id"]
        scenario_get = await client.get(f"/api/v1/scenarios/{scenario_row_id}", headers=_headers())
        assert scenario_get.status_code == 200
        assert scenario_get.json()["initial_state"]["refund_case_id"] == "CASE-G1-001"


async def test_run_events_timeline_report_and_list(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=20.0) as client:
        project_id = (
            await client.post(
                "/api/v1/projects",
                headers=_headers(),
                json={"name": f"gate5-run-{uuid.uuid4().hex[:8]}"},
            )
        ).json()["id"]
        target_id = (
            await client.post(
                "/api/v1/targets",
                headers=_headers(),
                json={
                    "project_id": project_id,
                    "name": "local-refund",
                    "endpoint": gate1_services["mcp_url"],
                    "protocol_profile": "mcp-http-2026-07-28",
                },
            )
        ).json()["id"]
        contract_row_id = (
            await client.post(
                "/api/v1/contracts",
                headers=_headers(),
                json={
                    "project_id": project_id,
                    "contract": load_raw(ROOT / "tests/fixtures/refund_gate1.contract.yaml"),
                },
            )
        ).json()["id"]
        scenario = await client.post(
            "/api/v1/scenarios",
            headers=_headers(),
            json=_scenario_body(project_id, target_id, contract_row_id),
        )
        scenario_row_id = scenario.json()["id"]

        started = await client.post(
            "/api/v1/runs",
            headers=_headers(),
            json={"scenario_id": scenario_row_id},
        )
        assert started.status_code == 202, started.text
        run_id = started.json()["run_id"]
        run = await _wait_run(client, run_id)
        assert run["state"] == "COMPLETED"
        assert run["result"] == "PASS"
        scoped = OracleReader().snapshot("CASE-G1-001", run_id=run_id, order_id="ORDER-G1-001")
        assert scoped["effect_count"] == 1
        unrelated = OracleReader().snapshot(
            "CASE-G1-001", run_id=str(uuid.uuid4()), order_id="ORDER-G1-001"
        )
        assert unrelated["effect_count"] == 0
        assert unrelated["confidence"] == "UNKNOWN"

        events = await client.get(f"/api/v1/runs/{run_id}/events", headers=_headers())
        assert events.status_code == 200
        items = events.json()
        assert [item["sequence_no"] for item in items] == [1, 2, 3, 4, 5]
        assert items[0]["link_method"] == "EXPLICIT"
        assert any(item["event_type"] == "server.execution.accepted" for item in items)
        assert items[-1]["event_type"] == "run.finalized"

        timeline = await client.get(f"/api/v1/runs/{run_id}/timeline", headers=_headers())
        assert timeline.status_code == 200
        lanes = {lane["lane"]: lane["events"] for lane in timeline.json()["lanes"]}
        assert len(lanes["agent"]) == 1
        assert len(lanes["mcp"]) == 2
        assert len(lanes["backend"]) == 2

        paged_sequences: list[int] = []
        page_params: dict[str, int] = {"limit": 2}
        expected_pages = [(True, 2), (True, 4), (False, 5)]
        for expected_has_more, expected_next in expected_pages:
            page_response = await client.get(
                f"/api/v1/runs/{run_id}/timeline",
                headers=_headers(),
                params=page_params,
            )
            assert page_response.status_code == 200
            page = page_response.json()
            assert page["has_more"] is expected_has_more
            assert page["next_after_sequence"] == expected_next
            assert page["after_sequence"] == page_params.get("after_sequence", 0)
            assert page["limit"] == 2
            paged_sequences.extend(
                event["sequence_no"] for lane in page["lanes"] for event in lane["events"]
            )
            page_params = {"after_sequence": page["next_after_sequence"], "limit": 2}
        assert paged_sequences == [1, 2, 3, 4, 5]

        report_response = await client.get(f"/api/v1/runs/{run_id}/report", headers=_headers())
        assert report_response.status_code == 200
        report = report_response.json()
        Draft202012Validator(REPORT_SCHEMA).validate(report)
        assert report["result"] == "PASS"
        assert report["oracle_verdict"]["final_effect_count"] == 1
        assert report["metrics"]["contract_result"] == "PASS"
        assert report["violations"] == []

        html = await client.get(f"/api/v1/runs/{run_id}/report?format=html", headers=_headers())
        assert html.status_code == 200
        assert "Content-Security-Policy" in html.headers
        assert (
            html.headers["content-security-policy"]
            == "default-src 'none'; style-src 'unsafe-inline'"
        )
        assert html.headers["x-frame-options"] == "DENY"
        assert html.headers["x-content-type-options"] == "nosniff"
        assert html.headers["cache-control"] == "no-store"
        assert "ActionSemantics Lab Report" in html.text

        junit = await client.get(f"/api/v1/runs/{run_id}/report?format=junit", headers=_headers())
        assert junit.status_code == 200
        assert junit.headers["x-content-type-options"] == "nosniff"
        root = ET.fromstring(junit.text)
        assert root.tag == "testsuite"
        assert root.attrib["tests"] == "1"

        listed = await client.get(
            "/api/v1/runs", headers=_headers(), params={"project_id": project_id}
        )
        assert listed.status_code == 200
        assert any(item["run_id"] == run_id for item in listed.json())

        assert (await client.get(f"/api/v1/runs/{run_id}/events")).status_code == 401
        assert (
            await client.post(f"/api/v1/runs/{run_id}/cancel", headers=_headers())
        ).status_code == 409

        replay = await client.post(f"/api/v1/runs/{run_id}/replay", headers=_headers(), json={})
        assert replay.status_code == 202
        replay_run_id = replay.json()["run_id"]
        replay_run = await _wait_run(client, replay_run_id)
        assert replay_run["config_snapshot"]["replay_of_run_id"] == run_id
        sandbox = replay_run["config_snapshot"]["sandbox"]
        assert sandbox["refund_case_id"].startswith("CASE-REPLAY-")
        assert sandbox["order_id"].startswith("ORDER-REPLAY-")
        assert sandbox["provider_payment_id"].startswith("PAY-REPLAY-")
        manifest = replay_run["config_snapshot"]["replay_manifest"]
        assert manifest["source"]["run_id"] == run_id
        assert manifest["replay"]["seed"] == replay_run["seed"]
        assert manifest["restored"] == sorted(manifest["restored"])
        assert replay_run["result"] == "PASS"
        replay_report = await client.get(f"/api/v1/runs/{replay_run_id}/report", headers=_headers())
        assert replay_report.status_code == 200
        assert replay_report.json()["result"] == "PASS"
        assert OracleReader().snapshot("CASE-G1-001")["effect_count"] == 1

        exported = await client.get(
            f"/api/v1/runs/{run_id}/report?format=pytest", headers=_headers()
        )
        assert exported.status_code == 200
        assert exported.headers["content-type"].startswith("text/x-python")
        assert exported.headers["x-content-type-options"] == "nosniff"
        assert "def test_regression_" in exported.text
        assert "MAX_EFFECTS" in exported.text
        assert 'payload.get("status")' in exported.text
        export_dir = ROOT / ".scratch" / "exports"
        export_dir.mkdir(parents=True, exist_ok=True)
        export_path = export_dir / f"test_{run_id.replace('-', '_')}.py"
        export_path.write_text(exported.text, encoding="utf-8", newline="\n")
        env = os.environ.copy()
        env["ASL_REGRESSION_TARGET_URL"] = gate1_services["mcp_url"]
        env["ORACLE_DATABASE_URL"] = os.environ["ORACLE_DATABASE_URL"]
        env["SANDBOX_DATABASE_URL"] = os.environ["SANDBOX_DATABASE_URL"]

        def run_export() -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    str(export_path),
                    "-q",
                    f"--basetemp=.scratch/pytest-export-{run_id}",
                ],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )

        result = await asyncio.to_thread(run_export)
        assert result.returncode == 0, result.stdout + result.stderr
