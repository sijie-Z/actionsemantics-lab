"""P1 LLM-lane API gating: unset server config returns 422 without any paid call."""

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
from services.api.replay_manifest import seal_config_snapshot

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
TOKEN = "test-control-token"
CONTROL_URL = (
    "postgresql://asl_control_login:local-control-only-change-me@"
    f"{os.environ.get('ASL_PG_HOST', '127.0.0.1')}:{os.environ.get('ASL_PG_PORT', '55432')}"
    "/actionsemantics"
)
LLM_ENV_VARS = ("ANTHROPIC_API_KEY", "ASL_LLM_MODEL", "ASL_LLM_COST_BUDGET_USD")
API_KEY = "test-replay-key-not-real"
ENDPOINT = "https://llm-gateway.example.test/v1"


class _RecordingRunner:
    """Finalize without MCP and keep the worker kwargs for assertions."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def __call__(self, store: Any, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        store.finalize_run(kwargs["run_id"], state="COMPLETED", result="UNKNOWN")
        return {"result": "UNKNOWN"}


async def _wait_terminal(
    client: httpx2.AsyncClient, run_id: str, timeout: float = 15.0
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    last: dict[str, Any] = {}
    while time.monotonic() < deadline:
        response = await client.get(f"/api/v1/runs/{run_id}", headers=_headers())
        assert response.status_code == 200, response.text
        last = response.json()
        if last["state"] in {"COMPLETED", "FAILED", "ERROR", "CANCELLED", "UNKNOWN"}:
            return last
        await asyncio.sleep(0.05)
    raise AssertionError(f"run did not finish: {last}")


async def _create_llm_scenario(client: httpx2.AsyncClient) -> str:
    project_id = (
        await client.post(
            "/api/v1/projects",
            headers=_headers(),
            json={"name": f"llm-replay-{uuid.uuid4().hex[:8]}"},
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
    return scenario.json()["id"]


def _configure_llm(
    monkeypatch: pytest.MonkeyPatch,
    *,
    model: str = "source-model",
    budget: str = "9",
    input_price: str = "1.5",
    output_price: str = "2.5",
    timeout: str = "45",
    max_tokens: str = "2048",
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", API_KEY)
    monkeypatch.setenv("ASL_LLM_MODEL", model)
    monkeypatch.setenv("ASL_LLM_COST_BUDGET_USD", budget)
    monkeypatch.setenv("ASL_LLM_INPUT_USD_PER_MTOK", input_price)
    monkeypatch.setenv("ASL_LLM_OUTPUT_USD_PER_MTOK", output_price)
    monkeypatch.setenv("ASL_LLM_TIMEOUT_SECONDS", timeout)
    monkeypatch.setenv("ASL_LLM_MAX_TOKENS", max_tokens)
    monkeypatch.setenv("ASL_LLM_BASE_URL", ENDPOINT)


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


async def test_llm_replay_restores_snapshot_config_without_env_model(
    api_factory: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _configure_llm(monkeypatch)
    runner = _RecordingRunner()
    api_url = api_factory(runner=runner)

    async with httpx2.AsyncClient(base_url=api_url, timeout=10.0) as client:
        scenario_id = await _create_llm_scenario(client)
        source = await client.post(
            "/api/v1/runs",
            headers=_headers(),
            json={"scenario_id": scenario_id},
        )
        assert source.status_code == 202, source.text
        source_id = source.json()["run_id"]
        source_run = await _wait_terminal(client, source_id)
        assert source_run["config_snapshot"]["llm"]["model"] == "source-model"
        assert API_KEY not in str(source_run)

        monkeypatch.setenv("ASL_LLM_MODEL", "today-model")
        monkeypatch.setenv("ASL_LLM_COST_BUDGET_USD", "1")
        monkeypatch.setenv("ASL_LLM_INPUT_USD_PER_MTOK", "99")
        monkeypatch.setenv("ASL_LLM_OUTPUT_USD_PER_MTOK", "99")
        monkeypatch.setenv("ASL_LLM_TIMEOUT_SECONDS", "5")
        monkeypatch.setenv("ASL_LLM_MAX_TOKENS", "16")

        replay = await client.post(
            f"/api/v1/runs/{source_id}/replay",
            headers=_headers(),
            json={},
        )
        assert replay.status_code == 202, replay.text
        replay_run = replay.json()
        replay_id = replay_run["run_id"]
        await _wait_terminal(client, replay_id)

        replay_call = next(call for call in runner.calls if call["run_id"] == replay_id)
        config = replay_call["llm_config"]
        assert config.model == "source-model"
        assert config.base_url == ENDPOINT
        assert config.max_tokens == 2048
        assert config.timeout_seconds == 45.0
        assert str(config.cost_budget_usd) == "9"
        assert str(config.input_usd_per_mtok) == "1.5"
        assert str(config.output_usd_per_mtok) == "2.5"
        assert config.api_key == API_KEY

        snapshot_llm = replay_run["config_snapshot"]["llm"]
        assert snapshot_llm["model"] == "source-model"
        assert snapshot_llm["base_url"] == ENDPOINT
        assert snapshot_llm["parameters"]["max_tokens"] == 2048
        assert snapshot_llm["parameters"]["cost_budget_usd"] == "9"
        assert API_KEY not in str(replay_run)


async def test_llm_replay_pins_the_recorded_endpoint(
    api_factory: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _configure_llm(monkeypatch)
    runner = _RecordingRunner()
    api_url = api_factory(runner=runner)

    async with httpx2.AsyncClient(base_url=api_url, timeout=10.0) as client:
        scenario_id = await _create_llm_scenario(client)
        source = await client.post(
            "/api/v1/runs",
            headers=_headers(),
            json={"scenario_id": scenario_id},
        )
        assert source.status_code == 202, source.text
        source_id = source.json()["run_id"]
        await _wait_terminal(client, source_id)

        monkeypatch.setenv("ASL_LLM_BASE_URL", "https://other.example.test")
        rejected = await client.post(
            f"/api/v1/runs/{source_id}/replay",
            headers=_headers(),
            json={},
        )

        assert rejected.status_code == 409, rejected.text
        assert "differs from ASL_LLM_BASE_URL" in rejected.json()["message"]


async def test_llm_replay_rejects_recorded_identity_drift(
    api_factory: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A resealed snapshot with changed LLM code identity is a 409 conflict."""
    _configure_llm(monkeypatch)
    runner = _RecordingRunner()
    api_url = api_factory(runner=runner)

    async with httpx2.AsyncClient(base_url=api_url, timeout=10.0) as client:
        scenario_id = await _create_llm_scenario(client)
        source = await client.post(
            "/api/v1/runs",
            headers=_headers(),
            json={"scenario_id": scenario_id},
        )
        assert source.status_code == 202, source.text
        source_id = source.json()["run_id"]
        await _wait_terminal(client, source_id)

        # Re-seal after changing the recorded tool-schema identity so the
        # integrity check passes and the identity check is what rejects replay.
        with psycopg.connect(CONTROL_URL) as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT config_snapshot FROM control.runs WHERE id = %s",
                (source_id,),
            )
            row = cur.fetchone()
            assert row is not None
            snapshot = dict(row[0])
            snapshot["llm"]["tool_schema_sha256"] = "0" * 64
            snapshot = seal_config_snapshot(snapshot)
            cur.execute(
                "UPDATE control.runs SET config_snapshot = %s WHERE id = %s",
                (Jsonb(snapshot), source_id),
            )

        rejected = await client.post(
            f"/api/v1/runs/{source_id}/replay",
            headers=_headers(),
            json={},
        )

    assert rejected.status_code == 409, rejected.text
    assert "tool schema changed since the source run" in rejected.json()["message"]


async def test_llm_replay_without_a_server_key_returns_422(
    api_factory: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _configure_llm(monkeypatch)
    runner = _RecordingRunner()
    api_url = api_factory(runner=runner)

    async with httpx2.AsyncClient(base_url=api_url, timeout=10.0) as client:
        scenario_id = await _create_llm_scenario(client)
        source = await client.post(
            "/api/v1/runs",
            headers=_headers(),
            json={"scenario_id": scenario_id},
        )
        assert source.status_code == 202, source.text
        source_id = source.json()["run_id"]
        await _wait_terminal(client, source_id)

        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        rejected = await client.post(
            f"/api/v1/runs/{source_id}/replay",
            headers=_headers(),
            json={},
        )

        assert rejected.status_code == 422, rejected.text
        assert rejected.json()["message"].startswith("LLM agent adapter is not configured")
