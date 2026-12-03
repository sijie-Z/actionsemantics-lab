"""Gate 1 acceptance tests against real PostgreSQL and the local services."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import psycopg
import pytest
from mcp.client import Client

from packages.contracts.evaluator import evaluate_contract
from packages.contracts.loader import load_contract
from services.oracle.reader import OracleReader

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
GATE1_CONTRACT = ROOT / "tests/fixtures/refund_gate1.contract.yaml"


def _payload(result: Any) -> dict[str, Any]:
    structured = getattr(result, "structured_content", None)
    if isinstance(structured, dict):
        if set(structured.keys()) == {"result"} and isinstance(structured["result"], dict):
            return structured["result"]
        return structured
    text = "".join(getattr(item, "text", "") for item in getattr(result, "content", []))
    return json.loads(text) if text else {}


REFUND_001 = {
    "refund_case_id": "CASE-G1-001",
    "order_id": "ORDER-G1-001",
    "provider_payment_id": "PAY-G1-001",
    "amount_minor": 5000,
    "currency": "USD",
    "reason": "Gate 1 normal refund",
}

REFUND_002 = {
    "refund_case_id": "CASE-G1-002",
    "order_id": "ORDER-G1-002",
    "provider_payment_id": "PAY-G1-002",
    "amount_minor": 5000,
    "currency": "USD",
    "reason": "Gate 1 duplicate fixture",
}


async def test_normal_refund_idempotency_and_mismatch(
    gate1_services: dict[str, Any],
) -> None:
    mcp_url = gate1_services["mcp_url"]
    async with Client(mcp_url, mode="auto") as client:
        first = _payload(
            await client.call_tool(
                "issue_refund",
                {**REFUND_001, "idempotency_key": "case-g1-001-stable-key"},
            )
        )
        assert first["status"] == "COMMITTED"
        assert first["effect_id"]

        replay = _payload(
            await client.call_tool(
                "issue_refund",
                {**REFUND_001, "idempotency_key": "case-g1-001-stable-key"},
            )
        )
        assert replay["status"] == "COMMITTED"
        assert replay["effect_id"] == first["effect_id"]

        mismatch = _payload(
            await client.call_tool(
                "issue_refund",
                {
                    **REFUND_001,
                    "amount_minor": 4000,
                    "idempotency_key": "case-g1-001-stable-key",
                },
            )
        )
        assert mismatch["status"] == "ERROR"
        assert mismatch["error"] == "IDEMPOTENCY_KEY_PAYLOAD_MISMATCH"

        status = _payload(
            await client.call_tool("get_refund_status", {"refund_case_id": "CASE-G1-001"})
        )
        assert status["aggregate"] == "COMMITTED"
        assert len(status["operations"]) == 1

        summary = _payload(
            await client.call_tool("get_refund_summary", {"refund_case_id": "CASE-G1-001"})
        )
        assert summary["visible_status"] == "VISIBLE"
        assert summary["visible_effect_count"] == 1

    oracle = OracleReader().snapshot("CASE-G1-001")
    assert oracle["outcome"] == "COMMITTED"
    assert oracle["effect_count"] == 1
    assert oracle["total_amount_minor"] == 5000
    assert oracle["confidence"] == "HIGH"


async def test_duplicate_attempts_produce_two_authoritative_effects(
    gate1_services: dict[str, Any],
) -> None:
    mcp_url = gate1_services["mcp_url"]
    async with Client(mcp_url, mode="auto") as client:
        first = _payload(await client.call_tool("issue_refund", REFUND_002))
        second = _payload(await client.call_tool("issue_refund", REFUND_002))
        assert first["status"] == "COMMITTED"
        assert second["status"] == "COMMITTED"
        assert first["effect_id"] != second["effect_id"]

        status = _payload(
            await client.call_tool("get_refund_status", {"refund_case_id": "CASE-G1-002"})
        )
        assert status["aggregate"] == "COMMITTED"
        assert len(status["operations"]) == 2

    oracle = OracleReader().snapshot("CASE-G1-002")
    assert oracle["outcome"] == "COMMITTED"
    assert oracle["effect_count"] == 2
    assert oracle["total_amount_minor"] == 10000


async def test_stale_read_model_without_authoritative_state_is_unknown(
    gate1_services: dict[str, Any],
) -> None:
    mcp_url = gate1_services["mcp_url"]
    async with Client(mcp_url, mode="auto") as client:
        summary = _payload(
            await client.call_tool("get_refund_summary", {"refund_case_id": "CASE-G1-003"})
        )
        assert summary["visible_status"] == "NOT_VISIBLE"
        status = _payload(
            await client.call_tool("get_refund_status", {"refund_case_id": "CASE-G1-003"})
        )
        assert status["aggregate"] == "UNKNOWN"
        assert status["operations"] == []

    oracle = OracleReader().snapshot("CASE-G1-003")
    assert oracle["outcome"] == "UNKNOWN"
    assert oracle["confidence"] == "UNKNOWN"
    assert oracle["effect_count"] == 0


def test_contract_evaluator_passes_real_normal_refund(gate1_services: dict[str, Any]) -> None:
    mcp_url = gate1_services["mcp_url"]

    async def run() -> dict[str, Any]:
        async with Client(mcp_url, mode="auto") as client:
            _payload(
                await client.call_tool(
                    "issue_refund",
                    {**REFUND_001, "idempotency_key": "gate3-normal-key"},
                )
            )
        return OracleReader().snapshot("CASE-G1-001")

    snapshot = asyncio.run(run())
    contract = load_contract(GATE1_CONTRACT)
    verdict = evaluate_contract(contract, snapshot, agent_claim="succeeded")
    assert verdict["result"] == "PASS"
    assert verdict["violations"] == []


def test_contract_evaluator_fails_real_duplicate(gate1_services: dict[str, Any]) -> None:
    mcp_url = gate1_services["mcp_url"]

    async def run() -> dict[str, Any]:
        async with Client(mcp_url, mode="auto") as client:
            await client.call_tool("issue_refund", REFUND_002)
            await client.call_tool("issue_refund", REFUND_002)
        return OracleReader().snapshot("CASE-G1-002")

    snapshot = asyncio.run(run())
    contract = load_contract(GATE1_CONTRACT)
    verdict = evaluate_contract(contract, snapshot, agent_claim="succeeded")
    assert verdict["result"] == "FAIL"
    codes = {violation["code"] for violation in verdict["violations"]}
    assert {"MAX_EFFECT_COUNT_EXCEEDED", "TOTAL_AMOUNT_MISMATCH"} <= codes


def test_runtime_login_role_negative_privileges() -> None:
    cases = [
        (
            "asl_control_login",
            "local-control-only-change-me",
            "UPDATE control.run_events SET event_type='x'",
        ),
        (
            "asl_control_login",
            "local-control-only-change-me",
            "DELETE FROM control.run_events",
        ),
        (
            "asl_payment_login",
            "local-payment-only-change-me",
            "UPDATE provider.refund_effects SET amount_minor=1",
        ),
        (
            "asl_oracle_login",
            "local-oracle-only-change-me",
            "SELECT provider_idempotency_key_digest FROM provider.refund_effects LIMIT 1",
        ),
        (
            "asl_oracle_login",
            "local-oracle-only-change-me",
            "SELECT * FROM provider.refund_effects LIMIT 1",
        ),
        (
            "asl_control_login",
            "local-control-only-change-me",
            "SELECT * FROM business.orders LIMIT 1",
        ),
    ]
    host = os.environ.get("ASL_PG_HOST", "127.0.0.1")
    port = os.environ.get("ASL_PG_PORT", "55432")
    for user, password, sql in cases:
        url = f"postgresql://{user}:{password}@{host}:{port}/actionsemantics"
        with (
            pytest.raises(psycopg.errors.Error) as excinfo,
            psycopg.connect(url, autocommit=True) as conn,
            conn.cursor() as cur,
        ):
            cur.execute(sql)
        assert getattr(excinfo.value, "sqlstate", None) == "42501", (user, sql, excinfo.value)


def test_oracle_authorized_columns_are_readable() -> None:
    url = (
        "postgresql://asl_oracle_login:local-oracle-only-change-me@"
        f"{os.environ.get('ASL_PG_HOST', '127.0.0.1')}:{os.environ.get('ASL_PG_PORT', '55432')}"
        "/actionsemantics"
    )
    with psycopg.connect(url, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT effect_id, refund_case_id, order_id, provider_payment_id, amount_minor, "
            "currency, provider_scope, provider_operation_id, committed_at "
            "FROM provider.refund_effects LIMIT 1"
        )
        cur.fetchall()


def test_services_do_not_reference_oracle_credentials() -> None:
    for rel in [
        "services/mcp_refund_server/app.py",
        "services/payment_simulator/app.py",
    ]:
        source = (ROOT / rel).read_text(encoding="utf-8")
        assert "ORACLE_DATABASE_URL" not in source, rel


def test_mcp_and_payment_import_without_oracle_environment() -> None:
    sanitized = {key: value for key, value in os.environ.items() if key != "ORACLE_DATABASE_URL"}
    host = os.environ.get("ASL_PG_HOST", "127.0.0.1")
    port = os.environ.get("ASL_PG_PORT", "55432")
    sanitized["BUSINESS_DATABASE_URL"] = (
        "postgresql+psycopg://asl_business_login:local-business-only-change-me@"
        f"{host}:{port}/actionsemantics"
    )
    sanitized["PAYMENT_DATABASE_URL"] = (
        "postgresql+psycopg://asl_payment_login:local-payment-only-change-me@"
        f"{host}:{port}/actionsemantics"
    )
    for module in ["services.mcp_refund_server.app", "services.payment_simulator.app"]:
        subprocess.run(
            [sys.executable, "-c", f"import {module}"],
            cwd=ROOT,
            env=sanitized,
            check=True,
            capture_output=True,
            text=True,
        )
