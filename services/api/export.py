"""Executable Pytest regression export for a completed run."""

from __future__ import annotations

import json
from typing import Any

from services.api.reporting import build_report
from services.api.repository import Repository


def _literal(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def render_pytest(repo: Repository, run_id: str) -> str:
    report = build_report(repo, run_id)
    run = repo.get_run(run_id)
    if run is None:
        raise KeyError(run_id)
    scenario = repo.get_scenario(run["scenario_id"])
    if scenario is None:
        raise KeyError(run["scenario_id"])
    doc = scenario["scenario"]
    if doc.get("fault_plan"):
        raise ValueError(
            "Pytest export currently supports single-call no-fault scenarios only"
        )
    initial = doc["initial_state"]
    expected_count = int(
        (doc.get("expected_contract") or {}).get("expected_effect_count_for_this_arm", 1)
    )
    expected_amount = int(initial["amount_minor"]) * expected_count
    test_name = "test_regression_" + run_id.replace("-", "_")
    args = {
        "refund_case_id": initial["refund_case_id"],
        "order_id": initial["order_id"],
        "provider_payment_id": initial["provider_payment_id"],
        "amount_minor": initial["amount_minor"],
        "currency": initial["currency"],
        "idempotency_key": f"export-{run_id}",
    }
    order_total = int(initial.get("order_total_minor", int(initial["amount_minor"]) * 2))
    captured = int(initial.get("captured_amount_minor", int(initial["amount_minor"]) * 2))
    return f'''"""Generated regression test for ActionSemantics run {run_id}.

Scenario: {doc.get("scenario_id")}
Contract: {doc.get("contract_ref")}
Expected effects: {expected_count} / expected amount: {expected_amount} minor units
Report result at export time: {report["result"]}

Environment:
  ASL_REGRESSION_TARGET_URL  MCP Streamable HTTP endpoint
  ORACLE_DATABASE_URL        read-only Oracle connection (or a test replica)
  SANDBOX_DATABASE_URL       optional INSERT-only sandbox provisioning role;
                             if set, a fresh synthetic case is created
"""

from __future__ import annotations

import asyncio
import os
import uuid

import psycopg
from mcp.client import Client

BASE_CASE = {_literal(initial["refund_case_id"])}
BASE_ARGS = {_literal(args)}
EXPECTED_EFFECTS = {expected_count}
EXPECTED_AMOUNT = {expected_amount}
ORDER_TOTAL = {order_total}
CAPTURED = {captured}


def _db_url(name: str) -> str:
    value = os.environ[name]
    return value.replace("postgresql+psycopg://", "postgresql://")


def _snapshot(case_id: str) -> tuple[int, int]:
    with psycopg.connect(_db_url("ORACLE_DATABASE_URL")) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT count(*), coalesce(sum(amount_minor), 0) "
            "FROM provider.refund_effects WHERE refund_case_id = %s",
            (case_id,),
        )
        row = cur.fetchone()
        assert row is not None
        return int(row[0]), int(row[1])


def _provision() -> tuple[str, dict[str, object]]:
    if "SANDBOX_DATABASE_URL" not in os.environ:
        return BASE_CASE, BASE_ARGS
    suffix = uuid.uuid4().hex[:12]
    case_id = f"CASE-REG-{{suffix}}"
    order_id = f"ORDER-REG-{{suffix}}"
    payment_id = f"PAY-REG-{{suffix}}"
    with psycopg.connect(_db_url("SANDBOX_DATABASE_URL")) as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "INSERT INTO business.orders (order_id, currency, total_minor, status) "
            "VALUES (%s, %s, %s, 'CAPTURED')",
            (order_id, BASE_ARGS["currency"], ORDER_TOTAL),
        )
        cur.execute(
            "INSERT INTO business.refund_cases "
            "(refund_case_id, order_id, requested_amount_minor, currency, state) "
            "VALUES (%s, %s, %s, %s, 'OPEN')",
            (case_id, order_id, BASE_ARGS["amount_minor"], BASE_ARGS["currency"]),
        )
        cur.execute(
            "INSERT INTO provider.payment_authorizations "
            "(provider_payment_id, order_id, currency, captured_amount_minor) "
            "VALUES (%s, %s, %s, %s)",
            (payment_id, order_id, BASE_ARGS["currency"], CAPTURED),
        )
    fresh = dict(BASE_ARGS)
    fresh.update(
        refund_case_id=case_id,
        order_id=order_id,
        provider_payment_id=payment_id,
        idempotency_key=f"export-{{suffix}}",
    )
    return case_id, fresh


def {test_name}() -> None:
    case_id, args = _provision()
    before_count, before_amount = _snapshot(case_id)

    async def call() -> None:
        async with Client(os.environ["ASL_REGRESSION_TARGET_URL"], mode="auto") as client:
            await client.call_tool("issue_refund", args)

    asyncio.run(call())
    after_count, after_amount = _snapshot(case_id)
    assert after_count - before_count == EXPECTED_EFFECTS
    assert after_amount - before_amount == EXPECTED_AMOUNT
    assert after_count >= EXPECTED_EFFECTS
'''
