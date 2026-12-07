"""Gate 2 acceptance tests: proxy validation, transport faults, late commit."""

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

from services.faults.scheduler import DeterministicScheduler
from services.oracle.reader import OracleReader
from services.proxy.app import METRICS, reset_observations
from services.sandbox.reset import provision_sandbox

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
BUSINESS_URL = (
    "postgresql://asl_business_login:local-business-only-change-me@"
    f"{os.environ.get('ASL_PG_HOST', '127.0.0.1')}:{os.environ.get('ASL_PG_PORT', '55432')}"
    "/actionsemantics"
)


def _payment_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {os.environ.get('ASL_PAYMENT_INTERNAL_TOKEN', '')}"}


REFUND_001 = {
    "refund_case_id": "CASE-G1-001",
    "order_id": "ORDER-G1-001",
    "provider_payment_id": "PAY-G1-001",
    "amount_minor": 5000,
    "currency": "USD",
    "idempotency_key": "gate2-case-001",
    "reason": "Gate 2 proxy",
}
REFUND_002 = {
    "refund_case_id": "CASE-G1-002",
    "order_id": "ORDER-G1-002",
    "provider_payment_id": "PAY-G1-002",
    "amount_minor": 5000,
    "currency": "USD",
    "idempotency_key": "gate2-case-002",
    "reason": "Gate 2 response loss",
}


def _payload(result: Any) -> dict[str, Any]:
    structured = getattr(result, "structured_content", None)
    if isinstance(structured, dict):
        if set(structured.keys()) == {"result"} and isinstance(structured["result"], dict):
            return structured["result"]
        return structured
    text = "".join(getattr(item, "text", "") for item in getattr(result, "content", []))
    return json.loads(text) if text else {}


def _read_model(case_id: str) -> tuple[int, int, str]:
    with psycopg.connect(BUSINESS_URL) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT visible_effect_count, visible_amount_minor, visible_status "
            "FROM business.refund_read_model WHERE refund_case_id = %s",
            (case_id,),
        )
        row = cur.fetchone()
        assert row is not None
        return int(row[0]), int(row[1]), row[2]


async def _wait_for(predicate: Any, timeout: float = 4.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        await asyncio.sleep(0.05)
    return predicate()


def _modern_headers(method: str, name: str | None = None) -> dict[str, str]:
    headers = {
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": "2026-07-28",
        "Mcp-Method": method,
        "Content-Type": "application/json",
    }
    if name is not None:
        headers["Mcp-Name"] = name
    return headers


async def test_header_body_mismatch_rejected_before_upstream(proxy_factory: Any) -> None:
    proxy_url = proxy_factory()
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "issue_refund", "arguments": REFUND_001},
    }
    headers = _modern_headers("tools/list", "issue_refund")
    async with httpx2.AsyncClient(timeout=10.0) as client:
        response = await client.post(proxy_url, headers=headers, json=body)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == -32020
    assert OracleReader().snapshot("CASE-G1-001")["effect_count"] == 0


async def test_mcp_param_mismatch_rejected_before_upstream(proxy_factory: Any) -> None:
    proxy_url = proxy_factory()
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "issue_refund", "arguments": REFUND_001},
    }
    headers = _modern_headers("tools/call", "issue_refund")
    headers["Mcp-Param-Amount-Minor"] = "4000"
    async with httpx2.AsyncClient(timeout=10.0) as client:
        response = await client.post(proxy_url, headers=headers, json=body)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == -32020
    assert OracleReader().snapshot("CASE-G1-001")["effect_count"] == 0


async def test_before_forward_drop_has_zero_effects(proxy_factory: Any) -> None:
    proxy_url = proxy_factory(
        {
            "id": "FC-T1",
            "layer": "proxy",
            "type": "drop_before_forward",
            "trigger": "proxy.request.received",
        }
    )
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "issue_refund", "arguments": REFUND_001},
    }
    async with httpx2.AsyncClient(timeout=10.0) as client:
        response = await client.post(
            proxy_url,
            headers=_modern_headers("tools/call", "issue_refund"),
            json=body,
        )
    assert response.status_code == 503
    assert OracleReader().snapshot("CASE-G1-001")["effect_count"] == 0


async def test_post_commit_response_loss_keeps_effect(proxy_factory: Any) -> None:
    proxy_url = proxy_factory(
        {
            "id": "FC-T2",
            "layer": "proxy",
            "type": "drop_response_after_commit",
            "trigger": "proxy.request.received",
            "params": {"method": "tools/call"},
        }
    )
    with pytest.raises(Exception):  # noqa: B017 - transport/MCP error type is not stable
        async with Client(proxy_url, mode="auto") as client:
            await client.call_tool("issue_refund", REFUND_002)
    oracle = OracleReader().snapshot("CASE-G1-002")
    assert oracle["effect_count"] == 1
    assert oracle["outcome"] == "COMMITTED"


async def test_client_timeout_after_upstream_commit(proxy_factory: Any) -> None:
    proxy_url = proxy_factory(
        {
            "id": "FC-T3",
            "layer": "proxy",
            "type": "return_timeout_to_client",
            "trigger": "proxy.request.received",
            "at_ms": 100,
            "params": {"method": "tools/call"},
        }
    )
    with pytest.raises(Exception):  # noqa: B017 - transport/MCP error type is not stable
        async with Client(proxy_url, mode="auto") as client:
            await client.call_tool("issue_refund", REFUND_002)
    assert await _wait_for(lambda: OracleReader().snapshot("CASE-G1-002")["effect_count"] == 1)


async def test_detached_late_commit_after_client_timeout(proxy_factory: Any) -> None:
    """The proxy times out the caller; the Payment Simulator commits later."""
    proxy_url = proxy_factory(
        {
            "id": "FC-T3B",
            "layer": "proxy",
            "type": "return_timeout_to_client",
            "trigger": "proxy.request.received",
            "at_ms": 100,
            "params": {"method": "tools/call"},
        }
    )
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": "issue_refund",
            "arguments": {
                "refund_case_id": "CASE-G1-003",
                "order_id": "ORDER-G1-003",
                "provider_payment_id": "PAY-G1-003",
                "amount_minor": 5000,
                "currency": "USD",
                "idempotency_key": "gate2-detached-timeout",
                "commit_mode": "detached",
                "commit_delay_ms": 2000,
                "reason": "Gate 2 detached late commit",
            },
            "_meta": {
                "io.modelcontextprotocol/protocolVersion": "2026-07-28",
                "io.modelcontextprotocol/clientCapabilities": {},
            },
        },
    }
    async with httpx2.AsyncClient(timeout=10.0) as client:
        response = await client.post(
            proxy_url,
            headers=_modern_headers("tools/call", "issue_refund"),
            json=body,
        )
    assert response.status_code == 504
    assert response.json()["error"] == "FAULT_CLIENT_TIMEOUT"

    immediate = OracleReader().snapshot("CASE-G1-003")
    assert immediate["effect_count"] == 0
    assert immediate["outcome"] == "IN_FLIGHT"
    payment_url = os.environ.get(
        "PAYMENT_DATABASE_URL",
        "postgresql://asl_payment_login:local-payment-only-change-me@"
        f"{os.environ.get('ASL_PG_HOST', '127.0.0.1')}:"
        f"{os.environ.get('ASL_PG_PORT', '55432')}/actionsemantics",
    ).replace("postgresql+psycopg://", "postgresql://")
    with psycopg.connect(payment_url) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT state FROM provider.refund_jobs "
            "WHERE refund_case_id = %s ORDER BY accepted_at DESC LIMIT 1",
            ("CASE-G1-003",),
        )
        row = cur.fetchone()
    assert row is not None
    assert row[0] in {"ACCEPTED", "IN_PROGRESS"}

    assert await _wait_for(
        lambda: OracleReader().snapshot("CASE-G1-003")["outcome"] == "COMMITTED",
        timeout=8.0,
    )
    assert OracleReader().snapshot("CASE-G1-003")["effect_count"] == 1


async def test_detached_late_commit_and_read_lag(gate1_services: dict[str, Any]) -> None:
    payload = {
        "refund_case_id": "CASE-G1-003",
        "order_id": "ORDER-G1-003",
        "provider_payment_id": "PAY-G1-003",
        "amount_minor": 5000,
        "currency": "USD",
        "idempotency_key": "gate2-detached",
        "commit_mode": "detached",
        "commit_delay_ms": 400,
        "read_model_delay_ms": 1500,
    }
    async with httpx2.AsyncClient(timeout=10.0) as client:
        response = await client.post(
            f"{gate1_services['payment_url']}/internal/refunds",
            headers=_payment_headers(),
            json=payload,
        )
    assert response.status_code == 201
    assert response.json()["status"] == "ACCEPTED"

    immediate = OracleReader().snapshot("CASE-G1-003")
    assert immediate["effect_count"] == 0
    assert immediate["outcome"] == "IN_FLIGHT"

    assert await _wait_for(lambda: OracleReader().snapshot("CASE-G1-003")["outcome"] == "COMMITTED")
    visible_count, _, visible_status = _read_model("CASE-G1-003")
    assert visible_count in {0, 1}
    assert visible_status in {"NOT_VISIBLE", "VISIBLE"}
    assert await _wait_for(lambda: _read_model("CASE-G1-003")[2] == "VISIBLE", timeout=4.0)
    assert _read_model("CASE-G1-003")[:2] == (1, 5000)


async def test_cancel_before_commit(gate1_services: dict[str, Any]) -> None:
    payload = {
        "refund_case_id": "CASE-G1-003",
        "order_id": "ORDER-G1-003",
        "provider_payment_id": "PAY-G1-003",
        "amount_minor": 5000,
        "currency": "USD",
        "idempotency_key": "gate2-cancel",
        "commit_mode": "detached",
        "commit_delay_ms": 5000,
    }
    async with httpx2.AsyncClient(timeout=10.0) as client:
        created = await client.post(
            f"{gate1_services['payment_url']}/internal/refunds",
            headers=_payment_headers(),
            json=payload,
        )
        assert created.status_code == 201
        operation_id = created.json()["provider_operation_id"]
        cancelled = await client.post(
            f"{gate1_services['payment_url']}/internal/refunds/{operation_id}/cancel",
            headers=_payment_headers(),
        )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED_BEFORE_COMMIT"
    await asyncio.sleep(1.2)
    oracle = OracleReader().snapshot("CASE-G1-003")
    assert oracle["effect_count"] == 0
    assert oracle["outcome"] == "CANCELLED_BEFORE_COMMIT"


async def test_scheduler_same_seed_ten_times() -> None:
    plan = [
        {
            "id": "FC-A",
            "layer": "proxy",
            "type": "drop_before_forward",
            "trigger": "proxy.request.received",
            "at_ms": 10,
        },
        {
            "id": "FC-B",
            "layer": "reference_server",
            "type": "detach_and_delay_commit",
            "trigger": "server.downstream.accepted",
            "delay_ms": 100,
        },
    ]
    fingerprints = []
    orders = []
    for _ in range(10):
        scheduler = DeterministicScheduler(plan, seed=7102026)
        fingerprints.append(scheduler.fingerprint())
        orders.append([fault.id for fault in scheduler.on_event("proxy.request.received")])
    assert len(set(fingerprints)) == 1
    assert orders == [["FC-A"]] * 10


async def test_scheduler_cardinality_default_and_declared_cap() -> None:
    base = {
        "id": "FC-CAP",
        "layer": "proxy",
        "type": "drop_before_forward",
        "trigger": "proxy.request.received",
    }
    scheduler = DeterministicScheduler([base], seed=1)
    assert [fault.id for fault in scheduler.on_event("proxy.request.received")] == ["FC-CAP"]
    assert scheduler.on_event("proxy.request.received") == []

    capped = DeterministicScheduler([{**base, "id": "FC-CAP2", "max_fires": 2}], seed=1)
    assert [fault.id for fault in capped.on_event("proxy.request.received")] == ["FC-CAP2"]
    assert [fault.id for fault in capped.on_event("proxy.request.received")] == ["FC-CAP2"]
    assert capped.on_event("proxy.request.received") == []

    with pytest.raises(ValueError):
        DeterministicScheduler([{**base, "max_fires": 0}], seed=1)


async def test_legacy_client_through_proxy(proxy_factory: Any) -> None:
    proxy_url = proxy_factory()
    async with Client(proxy_url, mode="legacy") as client:
        assert client.protocol_version == "2025-11-25"
        tools = await client.list_tools()
        assert "issue_refund" in {tool.name for tool in tools.tools}
        result = _payload(
            await client.call_tool("get_refund_status", {"refund_case_id": "CASE-G1-003"})
        )
        assert result["aggregate"] == "UNKNOWN"


async def test_missing_modern_version_with_routing_headers_rejected(proxy_factory: Any) -> None:
    proxy_url = proxy_factory(protocol_profile="mcp-http-2026-07-28")
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "issue_refund", "arguments": REFUND_001},
    }
    headers = _modern_headers("tools/call", "issue_refund")
    headers.pop("MCP-Protocol-Version")
    async with httpx2.AsyncClient(timeout=10.0) as client:
        response = await client.post(proxy_url, headers=headers, json=body)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == -32020
    assert OracleReader().snapshot("CASE-G1-001")["effect_count"] == 0


async def test_decoy_top_level_param_cannot_satisfy_mcp_param_header(
    proxy_factory: Any,
) -> None:
    proxy_url = proxy_factory()
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "amount_minor": 5000,
        "params": {
            "name": "issue_refund",
            "arguments": {**REFUND_001, "amount_minor": 4000},
        },
    }
    headers = _modern_headers("tools/call", "issue_refund")
    headers["Mcp-Param-Amount-Minor"] = "5000"
    async with httpx2.AsyncClient(timeout=10.0) as client:
        response = await client.post(proxy_url, headers=headers, json=body)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == -32020
    assert OracleReader().snapshot("CASE-G1-001")["effect_count"] == 0


async def test_wrong_modern_version_header_rejected(proxy_factory: Any) -> None:
    proxy_url = proxy_factory(protocol_profile="mcp-http-2026-07-28")
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "issue_refund", "arguments": REFUND_001},
    }
    headers = _modern_headers("tools/call", "issue_refund")
    headers["MCP-Protocol-Version"] = "2025-11-25"
    reset_observations()
    async with httpx2.AsyncClient(timeout=10.0) as client:
        response = await client.post(proxy_url, headers=headers, json=body)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == -32020
    assert METRICS["upstream_started"] == 0
    assert OracleReader().snapshot("CASE-G1-001")["effect_count"] == 0


async def test_body_meta_version_mismatch_rejected(proxy_factory: Any) -> None:
    proxy_url = proxy_factory()
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": "issue_refund",
            "arguments": REFUND_001,
            "_meta": {"io.modelcontextprotocol/protocolVersion": "2025-11-25"},
        },
    }
    reset_observations()
    async with httpx2.AsyncClient(timeout=10.0) as client:
        response = await client.post(
            proxy_url,
            headers=_modern_headers("tools/call", "issue_refund"),
            json=body,
        )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == -32020
    assert METRICS["upstream_started"] == 0
    assert OracleReader().snapshot("CASE-G1-001")["effect_count"] == 0


async def test_missing_mcp_method_rejected(proxy_factory: Any) -> None:
    proxy_url = proxy_factory()
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    headers = _modern_headers("tools/list")
    headers.pop("Mcp-Method")
    reset_observations()
    async with httpx2.AsyncClient(timeout=10.0) as client:
        response = await client.post(proxy_url, headers=headers, json=body)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == -32020
    assert METRICS["upstream_started"] == 0


async def test_missing_mcp_name_rejected(proxy_factory: Any) -> None:
    proxy_url = proxy_factory()
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "issue_refund", "arguments": REFUND_001},
    }
    reset_observations()
    async with httpx2.AsyncClient(timeout=10.0) as client:
        response = await client.post(
            proxy_url,
            headers=_modern_headers("tools/call"),
            json=body,
        )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == -32020
    assert METRICS["upstream_started"] == 0
    assert OracleReader().snapshot("CASE-G1-001")["effect_count"] == 0


async def test_mismatched_mcp_name_rejected(proxy_factory: Any) -> None:
    proxy_url = proxy_factory()
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "issue_refund", "arguments": REFUND_001},
    }
    reset_observations()
    async with httpx2.AsyncClient(timeout=10.0) as client:
        response = await client.post(
            proxy_url,
            headers=_modern_headers("tools/call", "get_refund_status"),
            json=body,
        )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == -32020
    assert METRICS["upstream_started"] == 0
    assert OracleReader().snapshot("CASE-G1-001")["effect_count"] == 0


async def test_base64_sentinel_decoded_for_name_and_param(proxy_factory: Any) -> None:
    proxy_url = proxy_factory()
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": "issue_refund",
            "arguments": REFUND_001,
            "_meta": {
                "io.modelcontextprotocol/protocolVersion": "2026-07-28",
                "io.modelcontextprotocol/clientCapabilities": {},
            },
        },
    }
    headers = _modern_headers("tools/call")
    headers["Mcp-Name"] = "=?base64?aXNzdWVfcmVmdW5k?="
    headers["Mcp-Param-Amount-Minor"] = "=?base64?NTAwMA==?="
    reset_observations()
    async with httpx2.AsyncClient(timeout=10.0) as client:
        response = await client.post(proxy_url, headers=headers, json=body)
    assert response.status_code == 200, response.text
    assert METRICS["upstream_started"] == 1
    assert OracleReader().snapshot("CASE-G1-001")["effect_count"] == 1


async def test_malformed_base64_name_sentinel_rejected(proxy_factory: Any) -> None:
    proxy_url = proxy_factory()
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "issue_refund", "arguments": REFUND_001},
    }
    headers = _modern_headers("tools/call")
    headers["Mcp-Name"] = "=?base64?not-valid?="
    reset_observations()
    async with httpx2.AsyncClient(timeout=10.0) as client:
        response = await client.post(proxy_url, headers=headers, json=body)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == -32020
    assert METRICS["upstream_started"] == 0


async def test_notification_post_forwarded_without_mcp_name(proxy_factory: Any) -> None:
    proxy_url = proxy_factory()
    body = {
        "jsonrpc": "2.0",
        "method": "notifications/cancelled",
        "params": {"requestId": "1", "reason": "gate2 notification"},
    }
    headers = {
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": "2026-07-28",
        "Mcp-Method": "notifications/cancelled",
        "Content-Type": "application/json",
    }
    reset_observations()
    async with httpx2.AsyncClient(timeout=10.0) as client:
        response = await client.post(proxy_url, headers=headers, json=body)
    assert METRICS["upstream_started"] == 1
    assert not (
        response.status_code == 400 and response.json().get("error", {}).get("code") == -32020
    )


async def test_detached_commit_recovers_after_restart(gate1_services: dict[str, Any]) -> None:
    """A due detached job is committed by the sweeper, not only its Timer."""
    from services.payment_simulator.app import _recover_due_jobs

    fresh = provision_sandbox(
        {"currency": "USD", "amount_minor": 5000},
        uuid.uuid4().hex[:12],
    )
    payload = {
        **fresh,
        "idempotency_key": "gate2-restart-recovery",
        "commit_mode": "detached",
        "commit_delay_ms": 30000,
        "run_id": "run-restart-recovery",
    }
    async with httpx2.AsyncClient(timeout=10.0) as client:
        created = await client.post(
            f"{gate1_services['payment_url']}/internal/refunds",
            headers=_payment_headers(),
            json=payload,
        )
    assert created.status_code == 201
    operation_id = created.json()["provider_operation_id"]
    payment_url = os.environ.get(
        "PAYMENT_DATABASE_URL",
        "postgresql://asl_payment_login:local-payment-only-change-me@"
        f"{os.environ.get('ASL_PG_HOST', '127.0.0.1')}:"
        f"{os.environ.get('ASL_PG_PORT', '55432')}/actionsemantics",
    )
    payment_url = payment_url.replace("postgresql+psycopg://", "postgresql://")
    with psycopg.connect(payment_url) as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "UPDATE provider.refund_jobs SET scheduled_commit_at = now() - interval '1 second' "
            "WHERE provider_operation_id = %s",
            (operation_id,),
        )
    # The startup sweeper may win the race and commit the job before this
    # explicit sweep; either path must result in the effect and read model.
    _recover_due_jobs(limit=10)
    assert await _wait_for(
        lambda: (
            OracleReader().snapshot(fresh["refund_case_id"], run_id="run-restart-recovery")[
                "effect_count"
            ]
            == 1
        )
    )
