"""Gate 3 integration evidence: seed bounds at the API and database layers.

Gate 3 requires scenario, dry-run and replay seeds to be bounded by the RFC 8785
JCS safe integer maximum in the API, and ``control.scenarios.seed`` /
``control.runs.seed`` to enforce the same bound at the database layer.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from pathlib import Path
from typing import Any

import httpx2
import psycopg
import pytest
from mcp.client import Client

from packages.contracts.loader import load_raw
from services.oracle.reader import OracleReader

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
TOKEN = "test-control-token"
MAX_JCS_SEED = 2**53 - 1
CONTROL_URL = (
    "postgresql://asl_control_login:local-control-only-change-me@"
    f"{os.environ.get('ASL_PG_HOST', '127.0.0.1')}:{os.environ.get('ASL_PG_PORT', '55432')}"
    "/actionsemantics"
)

DRY_RUN_PLAN: list[dict[str, Any]] = [
    {
        "id": "FC-G3-DRY",
        "layer": "proxy",
        "type": "drop_before_forward",
        "trigger": "proxy.request.received",
        "at_ms": 0,
    }
]


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {TOKEN}"}


def _payload(result: Any) -> dict[str, Any]:
    structured = getattr(result, "structured_content", None)
    if isinstance(structured, dict):
        if set(structured.keys()) == {"result"} and isinstance(structured["result"], dict):
            return structured["result"]
        return structured
    text = "".join(getattr(item, "text", "") for item in getattr(result, "content", []))
    return json.loads(text) if text else {}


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


async def _scenario_dependencies(client: httpx2.AsyncClient, mcp_url: str) -> tuple[str, str, str]:
    project = await client.post(
        "/api/v1/projects",
        headers=_headers(),
        json={"name": f"gate3-seed-{uuid.uuid4().hex[:8]}"},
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
    return project_id, target.json()["id"], contract.json()["id"]


def _scenario_body(
    project_id: str, target_id: str, contract_id: str, *, seed: int
) -> dict[str, Any]:
    return {
        "project_id": project_id,
        "name": f"gate3-seed-{uuid.uuid4().hex[:8]}",
        "target_id": target_id,
        "contract_id": contract_id,
        "protocol_profile": "mcp-http-2026-07-28",
        "seed": seed,
        "initial_state": _initial_state(),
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


async def test_scenario_seed_is_bounded_at_the_api(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=30.0) as client:
        project_id, target_id, contract_id = await _scenario_dependencies(
            client, gate1_services["mcp_url"]
        )

        accepted = await client.post(
            "/api/v1/scenarios",
            headers=_headers(),
            json=_scenario_body(project_id, target_id, contract_id, seed=MAX_JCS_SEED),
        )
        assert accepted.status_code == 201, accepted.text
        scenario = await client.get(
            f"/api/v1/scenarios/{accepted.json()['id']}", headers=_headers()
        )
        assert scenario.status_code == 200, scenario.text
        assert scenario.json()["seed"] == MAX_JCS_SEED

        for bad_seed in (MAX_JCS_SEED + 1, -1):
            rejected = await client.post(
                "/api/v1/scenarios",
                headers=_headers(),
                json=_scenario_body(project_id, target_id, contract_id, seed=bad_seed),
            )
            assert rejected.status_code == 422, (bad_seed, rejected.text)


async def test_dry_run_seed_is_bounded_at_the_api(api_factory: Any) -> None:
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=10.0) as client:
        accepted = await client.post(
            "/api/v1/fault-plans/dry-run",
            headers=_headers(),
            json={"fault_plan": DRY_RUN_PLAN, "seed": MAX_JCS_SEED},
        )
        assert accepted.status_code == 200, accepted.text
        assert accepted.json()["seed"] == MAX_JCS_SEED

        for bad_seed in (MAX_JCS_SEED + 1, -1):
            rejected = await client.post(
                "/api/v1/fault-plans/dry-run",
                headers=_headers(),
                json={"fault_plan": DRY_RUN_PLAN, "seed": bad_seed},
            )
            assert rejected.status_code == 422, (bad_seed, rejected.text)


async def test_database_check_constraints_enforce_the_jcs_seed_bound(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    with psycopg.connect(CONTROL_URL) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conrelid IN ('control.scenarios'::regclass, 'control.runs'::regclass) "
            "AND conname IN ('ck_scenarios_seed_jcs', 'ck_runs_seed_jcs')"
        )
        constraints: dict[str, str] = dict(cur.fetchall())
    assert set(constraints) == {"ck_scenarios_seed_jcs", "ck_runs_seed_jcs"}
    for definition in constraints.values():
        assert "seed >= 0" in definition
        assert "9007199254740991" in definition

    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=30.0) as client:
        project_id, target_id, contract_id = await _scenario_dependencies(
            client, gate1_services["mcp_url"]
        )
        created = await client.post(
            "/api/v1/scenarios",
            headers=_headers(),
            json=_scenario_body(project_id, target_id, contract_id, seed=7102026),
        )
        assert created.status_code == 201, created.text
        scenario_id = created.json()["id"]

    insert_scenario = (
        "INSERT INTO control.scenarios "
        "(project_id, target_id, contract_id, name, protocol_profile, seed, "
        " scenario_json, content_hash) "
        "SELECT project_id, target_id, contract_id, %s, protocol_profile, %s, "
        "scenario_json, content_hash FROM control.scenarios WHERE id = %s"
    )
    insert_run = (
        "INSERT INTO control.runs "
        "(project_id, scenario_id, state, protocol_profile, agent_adapter, seed) "
        "SELECT project_id, id, 'QUEUED', protocol_profile, 'scripted', %s "
        "FROM control.scenarios WHERE id = %s"
    )
    with psycopg.connect(CONTROL_URL, autocommit=True) as conn, conn.cursor() as cur:
        for bad_seed in (-1, MAX_JCS_SEED + 1):
            with pytest.raises(psycopg.errors.CheckViolation):
                cur.execute(
                    insert_scenario,
                    (f"gate3-bad-{bad_seed}-{uuid.uuid4().hex[:8]}", bad_seed, scenario_id),
                )
            with pytest.raises(psycopg.errors.CheckViolation):
                cur.execute(insert_run, (bad_seed, scenario_id))
        cur.execute(
            insert_scenario,
            (f"gate3-max-{uuid.uuid4().hex[:8]}", MAX_JCS_SEED, scenario_id),
        )
        cur.execute(insert_run, (MAX_JCS_SEED, scenario_id))


REFUND_BASE = {
    "refund_case_id": "CASE-G1-001",
    "order_id": "ORDER-G1-001",
    "provider_payment_id": "PAY-G1-001",
    "amount_minor": 5000,
    "currency": "USD",
}


async def test_same_key_with_changed_ignored_reason_is_deduplicated(
    gate1_services: dict[str, Any],
) -> None:
    async with Client(gate1_services["mcp_url"], mode="auto") as client:
        first = _payload(
            await client.call_tool(
                "issue_refund",
                {
                    **REFUND_BASE,
                    "reason": "Gate 3 first reason",
                    "idempotency_key": "gate3-ignored-reason",
                },
            )
        )
        second = _payload(
            await client.call_tool(
                "issue_refund",
                {
                    **REFUND_BASE,
                    "reason": "Gate 3 changed reason",
                    "idempotency_key": "gate3-ignored-reason",
                },
            )
        )
    assert first["status"] == "COMMITTED"
    assert first["effect_id"]
    assert second["status"] == "COMMITTED"
    assert second["effect_id"] == first["effect_id"]
    oracle = OracleReader().snapshot("CASE-G1-001")
    assert oracle["effect_count"] == 1
    assert oracle["total_amount_minor"] == 5000


async def test_provider_rejects_same_key_changed_payload_with_409(
    gate1_services: dict[str, Any],
) -> None:
    url = f"{gate1_services['payment_url']}/internal/refunds"
    headers = {"Authorization": f"Bearer {os.environ['ASL_PAYMENT_INTERNAL_TOKEN']}"}
    body = {**REFUND_BASE, "idempotency_key": "gate3-409"}
    async with httpx2.AsyncClient(timeout=30.0) as client:
        first = await client.post(url, headers=headers, json=body)
        assert first.status_code == 201, first.text
        changed = await client.post(url, headers=headers, json={**body, "amount_minor": 4000})
    assert changed.status_code == 409, changed.text
    assert changed.json()["detail"] == "IDEMPOTENCY_KEY_PAYLOAD_MISMATCH"
    oracle = OracleReader().snapshot("CASE-G1-001")
    assert oracle["effect_count"] == 1


async def test_scenario_amounts_reject_float_bool_and_string(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=30.0) as client:
        project_id, target_id, contract_id = await _scenario_dependencies(
            client, gate1_services["mcp_url"]
        )
        for bad_value in (5000.0, True, "5000"):
            body = _scenario_body(project_id, target_id, contract_id, seed=7102026)
            body["initial_state"]["amount_minor"] = bad_value
            rejected = await client.post("/api/v1/scenarios", headers=_headers(), json=body)
            assert rejected.status_code == 422, (bad_value, rejected.text)
        accepted = await client.post(
            "/api/v1/scenarios",
            headers=_headers(),
            json=_scenario_body(project_id, target_id, contract_id, seed=7102026),
        )
        assert accepted.status_code == 201, accepted.text


async def test_contract_api_rejects_float_amount_invariant(api_factory: Any) -> None:
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=30.0) as client:
        project = await client.post(
            "/api/v1/projects",
            headers=_headers(),
            json={"name": f"gate3-contract-{uuid.uuid4().hex[:8]}"},
        )
        assert project.status_code == 201, project.text
        raw = load_raw(ROOT / "tests/fixtures/refund_gate1.contract.yaml")
        invariant = next(
            item for item in raw["invariants"] if item["type"] == "total_amount_equals"
        )
        invariant["value"] = 5000.5
        rejected = await client.post(
            "/api/v1/contracts",
            headers=_headers(),
            json={"project_id": project.json()["id"], "contract": raw},
        )
    assert rejected.status_code == 422, rejected.text
    assert "invariant value must be an integer" in rejected.text


async def _wait_run(
    client: httpx2.AsyncClient, run_id: str, timeout: float = 30.0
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


async def test_contract_permitting_two_effects_passes_real_oracle(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=30.0) as client:
        project = await client.post(
            "/api/v1/projects",
            headers=_headers(),
            json={"name": f"gate3-two-effects-{uuid.uuid4().hex[:8]}"},
        )
        assert project.status_code == 201, project.text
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
        assert target.status_code == 201, target.text

        raw_contract = load_raw(ROOT / "tests/fixtures/refund_gate1.contract.yaml")
        raw_contract["max_effects_per_action"] = 2
        for invariant in raw_contract["invariants"]:
            if invariant["type"] == "max_effect_count":
                invariant["value"] = 2
            if invariant["type"] == "total_amount_equals":
                invariant["value"] = 10000
        contract = await client.post(
            "/api/v1/contracts",
            headers=_headers(),
            json={"project_id": project_id, "contract": raw_contract},
        )
        assert contract.status_code == 201, contract.text

        scenario = await client.post(
            "/api/v1/scenarios",
            headers=_headers(),
            json={
                "project_id": project_id,
                "name": f"gate3-two-effects-{uuid.uuid4().hex[:8]}",
                "target_id": target.json()["id"],
                "contract_id": contract.json()["id"],
                "protocol_profile": "mcp-http-2026-07-28",
                "seed": 7102026,
                "initial_state": _initial_state(),
                "fault_plan": [
                    {
                        "id": "FC-G3-NEW-KEY",
                        "layer": "agent",
                        "type": "retry_with_new_idempotency_key",
                        "trigger": "agent.retry.decision",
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
                    "max_effects_per_action": 2,
                    "same_logical_action_across_retries": True,
                    "expected_result_for_this_arm": "DUPLICATE_EFFECT",
                    "expected_effect_count_for_this_arm": 2,
                    "result_is_deterministic_fixture_only": True,
                },
            },
        )
        assert scenario.status_code == 201, scenario.text

        started = await client.post(
            "/api/v1/runs", headers=_headers(), json={"scenario_id": scenario.json()["id"]}
        )
        assert started.status_code == 202, started.text
        run = await _wait_run(client, started.json()["run_id"])
        assert run["state"] == "COMPLETED", run
        assert run["result"] == "PASS", run

        report = await client.get(f"/api/v1/runs/{run['run_id']}/report", headers=_headers())
        assert report.status_code == 200, report.text
        report_json = report.json()

    oracle = OracleReader().snapshot("CASE-G1-001")
    assert oracle["effect_count"] == 2
    assert oracle["total_amount_minor"] == 10000
    assert report_json["result"] == "PASS"
    assert report_json["metrics"]["contract_result"] == "PASS"
    assert report_json["metrics"]["effect_count"] == 2
    assert report_json["violations"] == []
