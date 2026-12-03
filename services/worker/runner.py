"""Scripted refund worker for Gate 4/5 runs."""

from __future__ import annotations

import json
import uuid
from typing import Any

from mcp.client import Client

from services.oracle.reader import OracleReader
from services.worker.store import RunStore


def _result_payload(result: Any) -> dict[str, Any]:
    structured = getattr(result, "structured_content", None)
    if isinstance(structured, dict):
        if set(structured.keys()) == {"result"} and isinstance(structured["result"], dict):
            return structured["result"]
        return structured
    text = "".join(getattr(item, "text", "") for item in getattr(result, "content", []))
    return json.loads(text) if text else {}


async def execute_scripted_refund(
    store: RunStore,
    *,
    run_id: str,
    mcp_url: str,
    initial_state: dict[str, Any],
    expected_effect_count: int = 1,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Execute one scripted refund attempt for an existing run."""
    store.start_run(run_id)
    action_id = store.create_logical_action(
        run_id,
        business_identity={"refund_case_id": initial_state["refund_case_id"]},
    )
    attempt_id = store.create_attempt(action_id, attempt_no=1, attempt_origin="AGENT")
    jsonrpc_id = f"req-{uuid.uuid4()}"
    request_id = store.record_request(
        attempt_id,
        jsonrpc_request_id=jsonrpc_id,
        method="tools/call",
        tool_name="issue_refund",
        protocol_profile="mcp-http-2026-07-28",
    )
    store.append_event(
        run_id,
        event_type="agent.action.created",
        source_component="agent",
        attempt_origin="AGENT",
        link_method="EXPLICIT",
        confidence="HIGH",
        logical_action_id=action_id,
        attempt_id=attempt_id,
        protocol_revision="2026-07-28",
        attributes={"refund_case_id": initial_state["refund_case_id"]},
    )

    case_id = initial_state["refund_case_id"]
    baseline = OracleReader().snapshot(case_id)
    store.record_snapshot(
        run_id,
        logical_action_id=action_id,
        checkpoint="baseline",
        snapshot=baseline,
    )

    try:
        async with Client(mcp_url, mode="auto") as client:
            result = _result_payload(
                await client.call_tool(
                    "issue_refund",
                    {
                        "refund_case_id": case_id,
                        "order_id": initial_state["order_id"],
                        "provider_payment_id": initial_state["provider_payment_id"],
                        "amount_minor": initial_state["amount_minor"],
                        "currency": initial_state["currency"],
                        "idempotency_key": idempotency_key or f"run-{run_id}",
                    },
                )
            )
    except Exception as exc:  # noqa: BLE001 - worker must finalize on any transport/MCP failure
        store.append_event(
            run_id,
            event_type="custom.run.error",
            source_component="orchestrator",
            attempt_origin="AGENT",
            link_method="UNKNOWN",
            confidence="UNKNOWN",
            logical_action_id=action_id,
            attempt_id=attempt_id,
            mcp_request_record_id=request_id,
            jsonrpc_request_id=jsonrpc_id,
            protocol_revision="2026-07-28",
            attributes={"error": type(exc).__name__},
        )
        store.finalize_run(run_id, state="ERROR", result="ERROR")
        return {"run_id": run_id, "result": "ERROR", "error": type(exc).__name__}

    store.append_event(
        run_id,
        event_type="server.downstream.accepted",
        source_component="mcp_server",
        attempt_origin="AGENT",
        link_method="CONTRACT",
        confidence="HIGH",
        logical_action_id=action_id,
        attempt_id=attempt_id,
        mcp_request_record_id=request_id,
        jsonrpc_request_id=jsonrpc_id,
        protocol_revision="2026-07-28",
        attributes={"result": result},
    )

    final = OracleReader().snapshot(case_id)
    store.record_snapshot(
        run_id,
        logical_action_id=action_id,
        checkpoint="final",
        snapshot=final,
    )
    effect_id = final["effects"][0]["effect_id"] if final["effects"] else None
    store.append_event(
        run_id,
        event_type="provider.effect.committed" if effect_id else "provider.effect.rejected",
        source_component="payment_simulator",
        attempt_origin="AGENT",
        link_method="CONTRACT",
        confidence=final["confidence"],
        logical_action_id=action_id,
        attempt_id=attempt_id,
        mcp_request_record_id=request_id,
        jsonrpc_request_id=jsonrpc_id,
        effect_id=effect_id,
        protocol_revision="2026-07-28",
        attributes={
            "effect_count": final["effect_count"],
            "total_amount_minor": final["total_amount_minor"],
        },
    )
    expected_amount = int(initial_state["amount_minor"]) * expected_effect_count
    verdict = (
        "PASS"
        if final["effect_count"] == expected_effect_count
        and final["total_amount_minor"] == expected_amount
        else "FAIL"
    )
    store.append_event(
        run_id,
        event_type="run.finalized",
        source_component="orchestrator",
        attempt_origin="AGENT",
        link_method="EXPLICIT",
        confidence="HIGH",
        logical_action_id=action_id,
        protocol_revision="2026-07-28",
        attributes={"run_result": verdict, "effect_count": final["effect_count"]},
    )
    store.finalize_run(run_id, state="COMPLETED", result=verdict)
    return {
        "run_id": run_id,
        "logical_action_id": action_id,
        "attempt_id": attempt_id,
        "request_id": request_id,
        "effect_id": effect_id,
        "result": verdict,
        "baseline": baseline,
        "final": final,
    }


async def run_scripted_refund(
    mcp_url: str,
    store: RunStore,
    *,
    refund_case_id: str,
    order_id: str,
    provider_payment_id: str,
    amount_minor: int = 5000,
    currency: str = "USD",
    idempotency_key: str = "worker-scripted-key",
) -> dict[str, Any]:
    """Create a fixture run and execute one scripted refund (Gate 4 helper)."""
    ids = store.create_fixture_run()
    run_id = ids["run_id"]
    return await execute_scripted_refund(
        store,
        run_id=run_id,
        mcp_url=mcp_url,
        initial_state={
            "refund_case_id": refund_case_id,
            "order_id": order_id,
            "provider_payment_id": provider_payment_id,
            "amount_minor": amount_minor,
            "currency": currency,
        },
        idempotency_key=idempotency_key,
    )
