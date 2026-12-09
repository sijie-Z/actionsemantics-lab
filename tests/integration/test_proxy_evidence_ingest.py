"""Integration tests for the standalone-proxy evidence ingest endpoint."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import httpx2
import pytest

from packages.contracts.loader import load_raw

ROOT = Path(__file__).resolve().parents[2]
CONTRACT_FIXTURE = ROOT / "tests/fixtures/refund_gate1.contract.yaml"
TOKEN = "test-control-token"
EVIDENCE_TOKEN = "proxy-evidence-token"

_HEADERS = {"Authorization": f"Bearer {TOKEN}"}
_EVIDENCE_HEADERS = {"Authorization": f"Bearer {EVIDENCE_TOKEN}"}


def _create_run(api_url: str, mcp_url: str) -> str:
    with httpx2.Client(base_url=api_url, headers=_HEADERS, timeout=20.0) as client:
        project = client.post("/api/v1/projects", json={"name": f"proxyev-{uuid.uuid4().hex[:8]}"})
        assert project.status_code == 201, project.text
        target = client.post(
            "/api/v1/targets",
            json={
                "project_id": project.json()["id"],
                "name": "proxyev-target",
                "endpoint": mcp_url,
                "protocol_profile": "mcp-http-2026-07-28",
            },
        )
        assert target.status_code == 201, target.text
        contract = client.post(
            "/api/v1/contracts",
            json={
                "project_id": project.json()["id"],
                "contract": load_raw(CONTRACT_FIXTURE),
            },
        )
        assert contract.status_code == 201, contract.text
        scenario = client.post(
            "/api/v1/scenarios",
            json={
                "project_id": project.json()["id"],
                "name": f"proxyev-{uuid.uuid4().hex[:8]}",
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


def test_proxy_event_ingest_persists_for_the_run(
    api_factory: Any, gate1_services: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ASL_PROXY_EVIDENCE_TOKEN", EVIDENCE_TOKEN)
    api_url = api_factory()
    run_id = _create_run(api_url, gate1_services["mcp_url"])
    attributes = {"jsonrpc_request_id": 3, "method": "tools/call"}
    with httpx2.Client(base_url=api_url, timeout=10.0) as client:
        response = client.post(
            f"/internal/runs/{run_id}/proxy-events",
            json={"event_type": "proxy.request.received", "attributes": attributes},
            headers=_EVIDENCE_HEADERS,
        )
        assert response.status_code == 202, response.text
        assert response.json() == {"status": "accepted"}
        events = client.get(f"/api/v1/runs/{run_id}/events", headers=_HEADERS)
        assert events.status_code == 200, events.text
    proxied = [event for event in events.json() if event["event_type"] == "proxy.request.received"]
    assert len(proxied) == 1, events.text
    assert proxied[0]["source_component"] == "proxy"
    assert proxied[0]["attributes"] == attributes


def test_proxy_event_ingest_is_unavailable_without_a_configured_token(
    api_factory: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ASL_PROXY_EVIDENCE_TOKEN", raising=False)
    api_url = api_factory()
    run_id = str(uuid.uuid4())
    with httpx2.Client(base_url=api_url, timeout=10.0) as client:
        response = client.post(
            f"/internal/runs/{run_id}/proxy-events",
            json={"event_type": "proxy.request.received", "attributes": {}},
            headers=_EVIDENCE_HEADERS,
        )
    assert response.status_code == 503
    body = response.json()
    assert (
        body.get("code") == "PROXY_EVIDENCE_NOT_CONFIGURED"
        or "PROXY_EVIDENCE_NOT_CONFIGURED" in response.text
    )


def test_proxy_event_ingest_requires_the_evidence_bearer(
    api_factory: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ASL_PROXY_EVIDENCE_TOKEN", EVIDENCE_TOKEN)
    api_url = api_factory()
    run_id = str(uuid.uuid4())
    with httpx2.Client(base_url=api_url, timeout=10.0) as client:
        missing = client.post(
            f"/internal/runs/{run_id}/proxy-events",
            json={"event_type": "proxy.request.received", "attributes": {}},
        )
        wrong = client.post(
            f"/internal/runs/{run_id}/proxy-events",
            json={"event_type": "proxy.request.received", "attributes": {}},
            headers={"Authorization": "Bearer wrong-token"},
        )
        control = client.post(
            f"/internal/runs/{run_id}/proxy-events",
            json={"event_type": "proxy.request.received", "attributes": {}},
            headers=_HEADERS,
        )
    assert missing.status_code == 401
    assert wrong.status_code == 401
    assert control.status_code == 401


def test_proxy_event_ingest_validates_run_and_event(
    api_factory: Any, gate1_services: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ASL_PROXY_EVIDENCE_TOKEN", EVIDENCE_TOKEN)
    api_url = api_factory()
    run_id = _create_run(api_url, gate1_services["mcp_url"])
    with httpx2.Client(base_url=api_url, timeout=10.0) as client:
        unknown_run = client.post(
            f"/internal/runs/{uuid.uuid4()}/proxy-events",
            json={"event_type": "proxy.request.received", "attributes": {}},
            headers=_EVIDENCE_HEADERS,
        )
        bad_type = client.post(
            f"/internal/runs/{run_id}/proxy-events",
            json={"event_type": "run.recovered", "attributes": {}},
            headers=_EVIDENCE_HEADERS,
        )
        bad_attributes = client.post(
            f"/internal/runs/{run_id}/proxy-events",
            json={"event_type": "proxy.request.received", "attributes": "nope"},
            headers=_EVIDENCE_HEADERS,
        )
        too_large = client.post(
            f"/internal/runs/{run_id}/proxy-events",
            json={
                "event_type": "proxy.request.received",
                "attributes": {"blob": "x" * 5000},
            },
            headers=_EVIDENCE_HEADERS,
        )
    assert unknown_run.status_code == 404
    assert bad_type.status_code == 422
    assert bad_attributes.status_code == 422
    assert too_large.status_code == 413
