"""Gate 7 reliability matrix: deterministic profile comparisons (FR-072)."""

from __future__ import annotations

import os
import uuid
from pathlib import Path
from typing import Any

import httpx2
import pytest

from packages.contracts.loader import load_raw, validate_contract
from services.api.repository import Repository
from services.worker.store import RunStore

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
CONTRACT_FIXTURE = ROOT / "tests/fixtures/refund_gate1.contract.yaml"
TOKEN = "test-control-token"
CONTROL_URL = (
    "postgresql://asl_control_login:local-control-only-change-me@"
    f"{os.environ.get('ASL_PG_HOST', '127.0.0.1')}:{os.environ.get('ASL_PG_PORT', '55432')}"
    "/actionsemantics"
)


def _new_project(repo: Repository, label: str) -> str:
    project = repo.create_project(f"matrix-{label}-{uuid.uuid4().hex[:8]}")
    return str(project["id"])


def _new_target(repo: Repository, project_id: str, protocol_profile: str) -> str:
    target = repo.create_target(
        project_id=project_id,
        name=f"matrix-target-{uuid.uuid4().hex[:8]}",
        endpoint="http://127.0.0.1:1/mcp",
        protocol_profile=protocol_profile,
        auth_ref=None,
        environment_profile="local",
    )
    return str(target["id"])


def _contract_row(
    repo: Repository,
    project_id: str,
    contract_id: str,
    version: int,
) -> str:
    raw = load_raw(CONTRACT_FIXTURE)
    raw["contract_id"] = contract_id
    raw["version"] = version
    created = repo.create_contract(project_id, validate_contract(raw))
    return str(created["id"])


def _seed_run(
    repo: Repository,
    store: RunStore,
    *,
    project_id: str,
    target_id: str,
    contract_row_id: str,
    protocol_profile: str,
    agent_adapter: str,
    fault_plan: list[dict[str, Any]],
    result: str | None,
    scenario_extra: dict[str, Any] | None = None,
) -> str:
    suffix = uuid.uuid4().hex[:10]
    scenario = repo.create_scenario(
        project_id=project_id,
        target_id=target_id,
        contract_row_id=contract_row_id,
        name=f"matrix-{suffix}",
        protocol_profile=protocol_profile,
        seed=1,
        scenario_json={
            "scenario_id": f"scenario-{suffix}",
            "fault_plan": fault_plan,
            **(scenario_extra or {}),
        },
    )
    run = repo.create_run(
        project_id=project_id,
        scenario_id=str(scenario["id"]),
        protocol_profile=protocol_profile,
        agent_adapter=agent_adapter,
        seed=1,
        config_snapshot={},
    )
    run_id = str(run["run_id"])
    if result == "PASS":
        # PASS requires an authoritative final snapshot; the matrix fixture
        # still exercises grouping rather than contract evaluation.
        store.record_snapshot(
            run_id,
            logical_action_id=f"la-matrix-{suffix}",
            checkpoint="final",
            snapshot={
                "outcome": "COMMITTED",
                "confidence": "HIGH",
                "link_method": "CONTRACT",
                "effect_count": 1,
                "total_amount_minor": 5000,
                "evidence_source": "test.matrix_fixture",
                "query_version": "test-v1",
                "observed_at": "2026-12-05T00:00:00+00:00",
            },
        )
    if result is not None:
        store.finalize_run(run_id, state="COMPLETED", result=result)
    return run_id


def test_reliability_matrix_groups_and_project_filter(gate1_services: dict[str, Any]) -> None:
    repo = Repository(CONTROL_URL)
    store = RunStore(CONTROL_URL)

    modern = "mcp-http-2026-07-28"
    legacy = "mcp-http-2025-11-25"

    project_a = _new_project(repo, "a")
    target_modern = _new_target(repo, project_a, modern)
    target_legacy = _new_target(repo, project_a, legacy)
    contract_v1 = _contract_row(repo, project_a, "refund-gate1-v1", 1)
    contract_v2 = _contract_row(repo, project_a, "refund-gate1-v2", 2)

    drop_then_timeout = [
        {"type": "drop_before_forward"},
        {"type": "return_timeout_to_client"},
    ]
    for result in ("PASS", "PASS", "FAIL"):
        _seed_run(
            repo,
            store,
            project_id=project_a,
            target_id=target_modern,
            contract_row_id=contract_v1,
            protocol_profile=modern,
            agent_adapter="scripted",
            fault_plan=drop_then_timeout,
            result=result,
        )
    # Same fault set in a different order must collapse into the same cell.
    _seed_run(
        repo,
        store,
        project_id=project_a,
        target_id=target_modern,
        contract_row_id=contract_v1,
        protocol_profile=modern,
        agent_adapter="scripted",
        fault_plan=list(reversed(drop_then_timeout)),
        result="PASS",
    )
    for result in ("UNKNOWN", "ERROR", "CANCELLED"):
        _seed_run(
            repo,
            store,
            project_id=project_a,
            target_id=target_legacy,
            contract_row_id=contract_v1,
            protocol_profile=legacy,
            agent_adapter="scripted",
            fault_plan=[],
            result=result,
        )
    # A run with no verdict yet stays in `other`, never PASS/FAIL.
    _seed_run(
        repo,
        store,
        project_id=project_a,
        target_id=target_legacy,
        contract_row_id=contract_v1,
        protocol_profile=legacy,
        agent_adapter="scripted",
        fault_plan=[],
        result=None,
    )
    _seed_run(
        repo,
        store,
        project_id=project_a,
        target_id=target_modern,
        contract_row_id=contract_v2,
        protocol_profile=modern,
        agent_adapter="llm",
        fault_plan=[{"type": "duplicate_delivery"}],
        result="FAIL",
    )

    rows = repo.reliability_matrix(project_a)
    assert [
        (
            row["protocol_profile"],
            row["agent_adapter"],
            row["model_provider"],
            row["model_name"],
            row["target_environment"],
            row["contract_id"],
            row["contract_version"],
            row["faults"],
            row["idempotency_policy"],
            row["reconciliation_policy"],
            row["total"],
            row["pass"],
            row["fail"],
            row["unknown"],
            row["error"],
            row["other"],
        )
        for row in rows
    ] == [
        (
            legacy,
            "scripted",
            "none",
            "none",
            "local",
            "refund-gate1-v1",
            1,
            "none",
            "unspecified",
            "unspecified",
            4,
            0,
            0,
            1,
            1,
            2,
        ),
        (
            modern,
            "llm",
            "none",
            "none",
            "local",
            "refund-gate1-v2",
            2,
            "duplicate_delivery",
            "unspecified",
            "unspecified",
            1,
            0,
            1,
            0,
            0,
            0,
        ),
        (
            modern,
            "scripted",
            "none",
            "none",
            "local",
            "refund-gate1-v1",
            1,
            "drop_before_forward+return_timeout_to_client",
            "unspecified",
            "unspecified",
            4,
            3,
            1,
            0,
            0,
            0,
        ),
    ]
    assert {row["project_id"] for row in rows} == {project_a}
    assert sum(row["total"] for row in rows) == 9

    project_b = _new_project(repo, "b")
    target_b = _new_target(repo, project_b, modern)
    contract_b = _contract_row(repo, project_b, "matrix-other-contract", 1)
    _seed_run(
        repo,
        store,
        project_id=project_b,
        target_id=target_b,
        contract_row_id=contract_b,
        protocol_profile=modern,
        agent_adapter="scripted",
        fault_plan=[{"type": "return_timeout_to_client"}],
        result="PASS",
    )

    rows_b = repo.reliability_matrix(project_b)
    assert len(rows_b) == 1
    assert rows_b[0]["contract_id"] == "matrix-other-contract"
    assert rows_b[0]["total"] == 1
    assert rows_b[0]["pass"] == 1
    assert rows_b[0]["fail"] == 0

    all_rows = repo.reliability_matrix()
    assert sum(row["total"] for row in all_rows) >= 10
    assert any(row["contract_id"] == "matrix-other-contract" for row in all_rows)


async def test_matrix_api_bearer_and_project_payload(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    repo = Repository(CONTROL_URL)
    store = RunStore(CONTROL_URL)
    project_id = _new_project(repo, "api")
    target_id = _new_target(repo, project_id, "mcp-http-2026-07-28")
    contract_row = _contract_row(repo, project_id, "matrix-api-contract", 3)
    _seed_run(
        repo,
        store,
        project_id=project_id,
        target_id=target_id,
        contract_row_id=contract_row,
        protocol_profile="mcp-http-2026-07-28",
        agent_adapter="scripted",
        fault_plan=[{"type": "close_client_sse"}],
        result="PASS",
    )

    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=10.0) as client:
        unauthenticated = await client.get("/api/v1/matrix")
        assert unauthenticated.status_code == 401
        bad_query = await client.get(
            "/api/v1/matrix",
            headers={"Authorization": f"Bearer {TOKEN}"},
            params={"project_id": "not-a-uuid"},
        )
        assert bad_query.status_code == 400

        response = await client.get(
            "/api/v1/matrix",
            headers={"Authorization": f"Bearer {TOKEN}"},
            params={"project_id": project_id},
        )
        assert response.status_code == 200
        payload = response.json()
        assert set(payload) == {"rows", "total_runs"}
        assert payload["total_runs"] == 1
        assert payload["rows"] == [
            {
                "project_id": project_id,
                "protocol_profile": "mcp-http-2026-07-28",
                "agent_adapter": "scripted",
                "model_provider": "none",
                "model_name": "none",
                "target_environment": "local",
                "contract_id": "matrix-api-contract",
                "contract_version": 3,
                "faults": "close_client_sse",
                "idempotency_policy": "unspecified",
                "reconciliation_policy": "unspecified",
                "total": 1,
                "pass": 1,
                "fail": 0,
                "unknown": 0,
                "error": 0,
                "other": 0,
            }
        ]


def test_matrix_separates_policy_and_fault_parameter_dimensions(
    gate1_services: dict[str, Any],
) -> None:
    repo = Repository(CONTROL_URL)
    store = RunStore(CONTROL_URL)
    modern = "mcp-http-2026-07-28"
    project = _new_project(repo, "dims")
    target = _new_target(repo, project, modern)
    contract = _contract_row(repo, project, "matrix-dims", 1)
    base_fault = {"type": "drop_before_forward", "params": {"bucket": "a"}, "max_fires": 2}
    base_arm = {"key_delivery_mode": "omit", "reconciliation_policy": "blind_retry"}

    def seed(fault_plan: list[dict[str, Any]], arm: dict[str, str]) -> None:
        _seed_run(
            repo,
            store,
            project_id=project,
            target_id=target,
            contract_row_id=contract,
            protocol_profile=modern,
            agent_adapter="scripted",
            fault_plan=fault_plan,
            result="PASS",
            scenario_extra={"experiment_arm": arm},
        )

    seed([base_fault], base_arm)
    seed([{**base_fault, "params": {"bucket": "b"}}], base_arm)
    seed([{**base_fault, "max_fires": 3}], base_arm)
    seed([base_fault], {"key_delivery_mode": "send", "reconciliation_policy": "blind_retry"})
    seed([base_fault], {"key_delivery_mode": "omit", "reconciliation_policy": "single_attempt"})
    extra = {"type": "delay_visibility", "params": {"delay_ms": 5}}
    seed([base_fault, extra], base_arm)
    seed([extra, base_fault], base_arm)

    rows = repo.reliability_matrix(project)
    assert all(row["project_id"] == project for row in rows)
    omit_blind = {
        row["faults"]: row["total"]
        for row in rows
        if row["idempotency_policy"] == "omit" and row["reconciliation_policy"] == "blind_retry"
    }
    assert len(omit_blind) == 4
    assert sum(omit_blind.values()) == 5
    assert any('"a"' in signature and "max_fires=2" in signature for signature in omit_blind)
    assert any('"b"' in signature for signature in omit_blind)
    assert any("max_fires=3" in signature for signature in omit_blind)
    combined = [total for signature, total in omit_blind.items() if "delay_visibility" in signature]
    assert combined == [2], omit_blind
    assert any(row["idempotency_policy"] == "send" for row in rows)
    assert any(
        row["idempotency_policy"] == "omit" and row["reconciliation_policy"] == "single_attempt"
        for row in rows
    )
