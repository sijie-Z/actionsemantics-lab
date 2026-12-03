"""P1 LLM-lane API gating: unset server config returns 422 without any paid call."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import httpx2
import pytest

from packages.contracts.loader import load_raw

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
TOKEN = "test-control-token"
LLM_ENV_VARS = ("ANTHROPIC_API_KEY", "ASL_LLM_MODEL", "ASL_LLM_COST_BUDGET_USD")


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {TOKEN}"}


def _llm_scenario_body(
    project_id: str,
    target_id: str,
    contract_row_id: str,
) -> dict[str, Any]:
    return {
        "project_id": project_id,
        "name": f"llm-gate-{uuid.uuid4().hex[:8]}",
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
        "agent_profile": {
            "adapter": "llm",
            "provider": "anthropic",
            "model": "claude-test-model",
            "model_version": "declared-test-version",
        },
        "expected_contract": {
            "max_effects_per_action": 1,
            "same_logical_action_across_retries": True,
            "expected_result_for_this_arm": "SINGLE_EFFECT",
            "expected_effect_count_for_this_arm": 1,
            "result_is_deterministic_fixture_only": True,
        },
    }


async def test_llm_adapter_returns_422_when_env_is_unset(
    api_factory: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in LLM_ENV_VARS:
        monkeypatch.delenv(name, raising=False)

    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=10.0) as client:
        project_id = (
            await client.post(
                "/api/v1/projects",
                headers=_headers(),
                json={"name": f"llm-gate-{uuid.uuid4().hex[:8]}"},
            )
        ).json()["id"]
        target_id = (
            await client.post(
                "/api/v1/targets",
                headers=_headers(),
                json={
                    "project_id": project_id,
                    "name": "llm-unused-target",
                    "endpoint": "http://127.0.0.1:1/mcp",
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
            json=_llm_scenario_body(project_id, target_id, contract_row_id),
        )
        assert scenario.status_code == 201, scenario.text
        scenario_row_id = scenario.json()["id"]

        rejected = await client.post(
            "/api/v1/runs",
            headers=_headers(),
            json={"scenario_id": scenario_row_id},
        )
        assert rejected.status_code == 422, rejected.text
        message = rejected.json()["message"]
        assert message.startswith("LLM agent adapter is not configured")

        runs = await client.get(
            "/api/v1/runs", headers=_headers(), params={"project_id": project_id}
        )
        assert runs.status_code == 200
        assert runs.json() == []
