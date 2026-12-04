"""Scripted refund worker for Gate 4/5/7 runs."""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any

from mcp.client import Client

from services.oracle.registry import get_oracle_adapter
from services.worker.store import RunStore

VALID_ATTEMPT_ORIGINS = {
    "AGENT",
    "CLIENT_SDK",
    "PROXY_FAULT",
    "TEST_DRIVER",
    "OPERATOR",
    "UNKNOWN",
}


def _result_payload(result: Any) -> dict[str, Any]:
    structured = getattr(result, "structured_content", None)
    if isinstance(structured, dict):
        if set(structured.keys()) == {"result"} and isinstance(structured["result"], dict):
            return structured["result"]
        return structured
    text = "".join(getattr(item, "text", "") for item in getattr(result, "content", []))
    return json.loads(text) if text else {}


def _attempt_key(base_key: str, attempt_no: int, *, same_idempotency_key: bool) -> str:
    """Attempt 1 always uses the base key; later attempts may use a fresh key."""
    if attempt_no == 1 or same_idempotency_key:
        return base_key
    return f"{base_key}-attempt-{attempt_no}"


def _duplicate_event(attempt_origin: str) -> tuple[str, str]:
    """Return (event_type, source_component) for a duplicate/retry attempt."""
    if attempt_origin == "PROXY_FAULT":
        return "proxy.request.received", "proxy"
    return "agent.retry.decision", "test_driver"


async def _call_issue_refund(
    mcp_url: str,
    arguments: dict[str, Any],
    *,
    mode: str = "auto",
) -> dict[str, Any]:
    """Call ``issue_refund`` over a dedicated MCP connection.

    A fresh ``Client`` per call means each concurrent attempt owns its own
    transport/session, so wall-clock concurrency is real rather than an SDK
    request queue behind one connection.
    """
    async with Client(mcp_url, mode=mode) as client:
        return _result_payload(await client.call_tool("issue_refund", arguments))


def _finalize_cancelled(
    store: RunStore,
    oracle: Any,
    *,
    run_id: str,
    action_id: str,
    case_id: str,
    order_id: str,
    baseline: dict[str, Any],
    attempts: list[dict[str, Any]],
    protocol_revision: str,
) -> dict[str, Any]:
    """Finalize a cancellation without turning absence of evidence into a verdict."""
    final = oracle.snapshot(case_id, run_id=run_id, order_id=order_id)
    store.record_snapshot(
        run_id,
        logical_action_id=action_id,
        checkpoint="final",
        snapshot=final,
    )
    store.append_event(
        run_id,
        event_type="custom.run.cancel.observed",
        source_component="orchestrator",
        attempt_origin="OPERATOR",
        link_method="EXPLICIT",
        confidence="HIGH",
        logical_action_id=action_id,
        protocol_revision=protocol_revision,
        attributes={"reason": "cancel_requested", "effect_count": final["effect_count"]},
    )
    store.append_event(
        run_id,
        event_type="run.finalized",
        source_component="orchestrator",
        attempt_origin="OPERATOR",
        link_method="EXPLICIT",
        confidence="HIGH",
        logical_action_id=action_id,
        protocol_revision=protocol_revision,
        attributes={
            "run_result": "CANCELLED",
            "reason": "cancel_requested",
            "effect_count": final["effect_count"],
        },
    )
    store.finalize_run(run_id, state="CANCELLED", result="CANCELLED")
    return {
        "run_id": run_id,
        "logical_action_id": action_id,
        "result": "CANCELLED",
        "baseline": baseline,
        "final": final,
        "attempts": attempts,
    }


async def execute_scripted_refund(
    store: RunStore,
    *,
    run_id: str,
    mcp_url: str,
    initial_state: dict[str, Any],
    expected_effect_count: int = 1,
    idempotency_key: str | None = None,
    attempts: int = 1,
    attempt_origin: str = "TEST_DRIVER",
    same_idempotency_key: bool = True,
    parent_attempt_links: bool = True,
    concurrent: bool = False,
    crash_after_backend_success: bool = False,
    protocol_profile: str = "mcp-http-2026-07-28",
    cost_budget_usd: float | None = None,
    tool_arguments: dict[str, Any] | None = None,
    agent_metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute one scripted refund logical action with one or more attempts.

    Attempt 1 is always an ``AGENT`` attempt. Attempts 2..N model duplicate
    delivery, concurrent attempts, or retries: they use ``attempt_origin`` and,
    when ``parent_attempt_links`` is true, link to the previous attempt through
    ``parent_attempt_id``.

    With ``concurrent=False`` the worker replays attempts sequentially through
    one MCP connection and appends each response event immediately. With
    ``concurrent=True`` all attempts, requests, and pre-call events are still
    created in deterministic attempt order, but the MCP calls are issued
    together with ``asyncio.gather`` over one dedicated MCP connection per
    attempt. Response events are appended only after the gather, in attempt
    order rather than completion order. A per-attempt exception is recorded as
    ``custom.run.error`` and the run finalizes ERROR/UNKNOWN: a partial call set
    never produces PASS or FAIL.

    Exactly one logical action and one baseline snapshot are created. The final
    Oracle snapshot is evaluated against ``expected_effect_count`` for the whole
    logical action, not ``attempts * expected_effect_count``. A same-key retry
    therefore passes with one effect; a new-key retry fails with two effects.

    ``tool_arguments`` replaces the scenario-built arguments for every attempt;
    the runner still injects the per-attempt idempotency key. ``agent_metadata``
    adds one ``agent.model.decision`` event after the action is created and must
    not contain credentials or raw model responses.
    """
    if attempts < 1:
        raise ValueError("attempts must be at least 1")
    legacy_profile = protocol_profile == "mcp-http-2025-11-25"
    protocol_revision = "2025-11-25" if legacy_profile else "2026-07-28"
    client_mode = "legacy" if legacy_profile else "auto"
    if attempt_origin not in VALID_ATTEMPT_ORIGINS:
        raise ValueError(f"unsupported attempt_origin: {attempt_origin}")

    oracle = get_oracle_adapter()
    store.start_run(run_id)
    case_id = initial_state["refund_case_id"]
    action_id = store.create_logical_action(
        run_id,
        business_identity={"refund_case_id": case_id},
    )
    tool_call_arguments = (
        dict(tool_arguments)
        if tool_arguments is not None
        else {
            "refund_case_id": case_id,
            "order_id": initial_state["order_id"],
            "provider_payment_id": initial_state["provider_payment_id"],
            "amount_minor": initial_state["amount_minor"],
            "currency": initial_state["currency"],
        }
    )
    baseline = oracle.snapshot(
        case_id,
        run_id=run_id,
        order_id=initial_state["order_id"],
    )
    store.record_snapshot(
        run_id,
        logical_action_id=action_id,
        checkpoint="baseline",
        snapshot=baseline,
    )
    if store.cancel_requested(run_id):
        return _finalize_cancelled(
            store,
            oracle,
            run_id=run_id,
            action_id=action_id,
            case_id=case_id,
            order_id=initial_state["order_id"],
            baseline=baseline,
            attempts=[],
            protocol_revision=protocol_revision,
        )

    base_key = idempotency_key or f"run-{run_id}"

    def prepare_attempt(attempt_no: int, parent_attempt_id: str | None) -> dict[str, Any]:
        """Create the attempt/request rows and pre-call events for one attempt."""
        current_origin = "AGENT" if attempt_no == 1 else attempt_origin
        attempt_id = store.create_attempt(
            action_id,
            attempt_no=attempt_no,
            attempt_origin=current_origin,
            parent_attempt_id=parent_attempt_id,
        )
        jsonrpc_id = f"req-{uuid.uuid4()}"
        request_id = store.record_request(
            attempt_id,
            jsonrpc_request_id=jsonrpc_id,
            method="tools/call",
            tool_name="issue_refund",
            protocol_profile="mcp-http-2026-07-28",
        )
        if attempt_no == 1:
            store.append_event(
                run_id,
                event_type="agent.action.created",
                source_component="agent",
                attempt_origin="AGENT",
                link_method="EXPLICIT",
                confidence="HIGH",
                logical_action_id=action_id,
                attempt_id=attempt_id,
                protocol_revision=protocol_revision,
                attributes={"refund_case_id": case_id},
            )
        else:
            event_type, source_component = _duplicate_event(current_origin)
            store.append_event(
                run_id,
                event_type=event_type,
                source_component=source_component,
                attempt_origin=current_origin,
                link_method="EXPLICIT",
                confidence="HIGH",
                logical_action_id=action_id,
                attempt_id=attempt_id,
                mcp_request_record_id=request_id,
                jsonrpc_request_id=jsonrpc_id,
                protocol_revision=protocol_revision,
                attributes={
                    "attempt_no": attempt_no,
                    "parent_attempt_id": parent_attempt_id,
                    "same_idempotency_key": same_idempotency_key,
                    "concurrent": concurrent,
                },
            )
        if agent_metadata is not None and attempt_no == 1:
            store.append_event(
                run_id,
                event_type="agent.model.decision",
                source_component="agent",
                attempt_origin="AGENT",
                link_method="EXPLICIT",
                confidence="HIGH",
                logical_action_id=action_id,
                attempt_id=attempt_id,
                protocol_revision=protocol_revision,
                attributes=dict(agent_metadata),
            )
        return {
            "attempt_id": attempt_id,
            "attempt_no": attempt_no,
            "attempt_origin": current_origin,
            "request_id": request_id,
            "jsonrpc_id": jsonrpc_id,
            "arguments": {
                **tool_call_arguments,
                "idempotency_key": _attempt_key(
                    base_key, attempt_no, same_idempotency_key=same_idempotency_key
                ),
            },
        }

    attempt_records: list[dict[str, Any]] = []
    if concurrent:
        # Prepare every attempt in deterministic order, then issue the calls
        # together. One dedicated MCP connection per attempt means the calls
        # overlap in wall-clock time. No sleeps or artificial barriers.
        attempt_specs: list[dict[str, Any]] = []
        previous_attempt_id: str | None = None
        for attempt_no in range(1, attempts + 1):
            parent_attempt_id = (
                previous_attempt_id if attempt_no > 1 and parent_attempt_links else None
            )
            spec = prepare_attempt(attempt_no, parent_attempt_id)
            attempt_specs.append(spec)
            previous_attempt_id = spec["attempt_id"]
        if store.cancel_requested(run_id):
            return _finalize_cancelled(
                store,
                oracle,
                run_id=run_id,
                action_id=action_id,
                case_id=case_id,
                order_id=initial_state["order_id"],
                baseline=baseline,
                attempts=attempt_records,
                protocol_revision=protocol_revision,
            )
        call_results = await asyncio.gather(
            *(
                _call_issue_refund(mcp_url, spec["arguments"], mode=client_mode)
                for spec in attempt_specs
            ),
            return_exceptions=True,
        )
        failed_specs: list[dict[str, Any]] = []
        for spec, call_result in zip(attempt_specs, call_results, strict=True):
            if isinstance(call_result, BaseException):
                if not isinstance(call_result, Exception):
                    raise call_result
                store.append_event(
                    run_id,
                    event_type="custom.run.error",
                    source_component="orchestrator",
                    attempt_origin=spec["attempt_origin"],
                    link_method="UNKNOWN",
                    confidence="UNKNOWN",
                    logical_action_id=action_id,
                    attempt_id=spec["attempt_id"],
                    mcp_request_record_id=spec["request_id"],
                    jsonrpc_request_id=spec["jsonrpc_id"],
                    protocol_revision=protocol_revision,
                    attributes={
                        "error": type(call_result).__name__,
                        "concurrent": True,
                    },
                )
                failed_specs.append(spec)
                attempt_records.append(
                    {
                        "attempt_id": spec["attempt_id"],
                        "request_id": spec["request_id"],
                        "jsonrpc_id": spec["jsonrpc_id"],
                        "error": type(call_result).__name__,
                    }
                )
                continue
            # A simulated post-commit crash must not also record a local
            # response as if it had been observed.
            if not crash_after_backend_success:
                store.append_event(
                    run_id,
                    event_type="server.downstream.accepted",
                    source_component="mcp_server",
                    attempt_origin=spec["attempt_origin"],
                    link_method="CONTRACT",
                    confidence="HIGH",
                    logical_action_id=action_id,
                    attempt_id=spec["attempt_id"],
                    mcp_request_record_id=spec["request_id"],
                    jsonrpc_request_id=spec["jsonrpc_id"],
                    protocol_revision=protocol_revision,
                    attributes={"result": call_result, "concurrent": True},
                )
            attempt_records.append(
                {
                    "attempt_id": spec["attempt_id"],
                    "request_id": spec["request_id"],
                    "jsonrpc_id": spec["jsonrpc_id"],
                    "result": call_result,
                    "effect_id": (
                        call_result.get("effect_id") if isinstance(call_result, dict) else None
                    ),
                }
            )
        if store.cancel_requested(run_id):
            return _finalize_cancelled(
                store,
                oracle,
                run_id=run_id,
                action_id=action_id,
                case_id=case_id,
                order_id=initial_state["order_id"],
                baseline=baseline,
                attempts=attempt_records,
                protocol_revision=protocol_revision,
            )
        if failed_specs:
            # A partial call set can commit an unknown number of effects. Keep
            # the final snapshot as evidence but never derive PASS/FAIL.
            final = oracle.snapshot(
                case_id,
                run_id=run_id,
                order_id=initial_state["order_id"],
            )
            store.record_snapshot(
                run_id,
                logical_action_id=action_id,
                checkpoint="final",
                snapshot=final,
            )
            store.append_event(
                run_id,
                event_type="run.finalized",
                source_component="orchestrator",
                attempt_origin="UNKNOWN",
                link_method="UNKNOWN",
                confidence="UNKNOWN",
                logical_action_id=action_id,
                protocol_revision=protocol_revision,
                attributes={
                    "run_result": "UNKNOWN",
                    "reason": "concurrent_attempt_failed",
                    "failed_attempt_count": len(failed_specs),
                    "attempt_count": attempts,
                    "effect_count": final["effect_count"],
                },
            )
            store.finalize_run(run_id, state="ERROR", result="UNKNOWN")
            return {
                "run_id": run_id,
                "logical_action_id": action_id,
                "result": "UNKNOWN",
                "error": "concurrent_attempt_failed",
                "baseline": baseline,
                "final": final,
                "attempts": attempt_records,
            }
    else:
        current_spec: dict[str, Any] | None = None
        try:
            async with Client(mcp_url, mode=client_mode) as client:
                previous_attempt_id = None
                for attempt_no in range(1, attempts + 1):
                    if store.cancel_requested(run_id):
                        return _finalize_cancelled(
                            store,
                            oracle,
                            run_id=run_id,
                            action_id=action_id,
                            case_id=case_id,
                            order_id=initial_state["order_id"],
                            baseline=baseline,
                            attempts=attempt_records,
                            protocol_revision=protocol_revision,
                        )
                    parent_attempt_id = (
                        previous_attempt_id if attempt_no > 1 and parent_attempt_links else None
                    )
                    current_spec = prepare_attempt(attempt_no, parent_attempt_id)
                    previous_attempt_id = current_spec["attempt_id"]
                    result = _result_payload(
                        await client.call_tool("issue_refund", current_spec["arguments"])
                    )
                    if not crash_after_backend_success:
                        store.append_event(
                            run_id,
                            event_type="server.downstream.accepted",
                            source_component="mcp_server",
                            attempt_origin=current_spec["attempt_origin"],
                            link_method="CONTRACT",
                            confidence="HIGH",
                            logical_action_id=action_id,
                            attempt_id=current_spec["attempt_id"],
                            mcp_request_record_id=current_spec["request_id"],
                            jsonrpc_request_id=current_spec["jsonrpc_id"],
                            protocol_revision=protocol_revision,
                            attributes={"result": result},
                        )
                    attempt_records.append(
                        {
                            "attempt_id": current_spec["attempt_id"],
                            "request_id": current_spec["request_id"],
                            "jsonrpc_id": current_spec["jsonrpc_id"],
                            "result": result,
                            "effect_id": (
                                result.get("effect_id") if isinstance(result, dict) else None
                            ),
                        }
                    )
        except Exception as exc:  # finalize ERROR/UNKNOWN on transport/MCP failure
            if current_spec is None:
                raise
            try:
                final = oracle.snapshot(
                    case_id,
                    run_id=run_id,
                    order_id=initial_state["order_id"],
                )
            except Exception:  # noqa: BLE001 - preserve the original run error
                final = None
            if final is not None:
                store.record_snapshot(
                    run_id,
                    logical_action_id=action_id,
                    checkpoint="final",
                    snapshot=final,
                )
            store.append_event(
                run_id,
                event_type="custom.run.error",
                source_component="orchestrator",
                attempt_origin=current_spec["attempt_origin"],
                link_method="UNKNOWN",
                confidence="UNKNOWN",
                logical_action_id=action_id,
                attempt_id=current_spec["attempt_id"],
                mcp_request_record_id=current_spec["request_id"],
                jsonrpc_request_id=current_spec["jsonrpc_id"],
                protocol_revision=protocol_revision,
                attributes={
                    "error": type(exc).__name__,
                    "oracle_evidence": "available" if final is not None else "unavailable",
                },
            )
            store.append_event(
                run_id,
                event_type="run.finalized",
                source_component="orchestrator",
                attempt_origin="UNKNOWN",
                link_method="UNKNOWN",
                confidence="UNKNOWN",
                logical_action_id=action_id,
                protocol_revision=protocol_revision,
                attributes={"run_result": "UNKNOWN", "reason": "worker_transport_error"},
            )
            store.finalize_run(run_id, state="ERROR", result="UNKNOWN")
            return {
                "run_id": run_id,
                "logical_action_id": action_id,
                "result": "UNKNOWN",
                "error": type(exc).__name__,
                "final": final,
                "attempts": attempt_records,
            }

    if store.cancel_requested(run_id):
        return _finalize_cancelled(
            store,
            oracle,
            run_id=run_id,
            action_id=action_id,
            case_id=case_id,
            order_id=initial_state["order_id"],
            baseline=baseline,
            attempts=attempt_records,
            protocol_revision=protocol_revision,
        )

    final = oracle.snapshot(
        case_id,
        run_id=run_id,
        order_id=initial_state["order_id"],
    )
    store.record_snapshot(
        run_id,
        logical_action_id=action_id,
        checkpoint="final",
        snapshot=final,
    )
    effect_id = final["effects"][0]["effect_id"] if final["effects"] else None
    if crash_after_backend_success and final["effect_count"] > 0:
        store.append_event(
            run_id,
            event_type="provider.effect.committed",
            source_component="payment_simulator",
            attempt_origin="AGENT",
            link_method="CONTRACT",
            confidence=final["confidence"],
            logical_action_id=action_id,
            attempt_id=attempt_records[0]["attempt_id"],
            mcp_request_record_id=attempt_records[0]["request_id"],
            jsonrpc_request_id=attempt_records[0]["jsonrpc_id"],
            effect_id=effect_id,
            protocol_revision=protocol_revision,
            attributes={
                "effect_count": final["effect_count"],
                "total_amount_minor": final["total_amount_minor"],
            },
        )
        store.append_event(
            run_id,
            event_type="custom.worker.crash_after_backend_success",
            source_component="mcp_server",
            attempt_origin="UNKNOWN",
            link_method="UNKNOWN",
            confidence="UNKNOWN",
            logical_action_id=action_id,
            protocol_revision=protocol_revision,
            attributes={
                "reason": "crash_after_backend_success_before_response_record",
                "effect_count": final["effect_count"],
                "local_response_recorded": False,
            },
        )
        store.append_event(
            run_id,
            event_type="run.finalized",
            source_component="orchestrator",
            attempt_origin="UNKNOWN",
            link_method="UNKNOWN",
            confidence="UNKNOWN",
            logical_action_id=action_id,
            protocol_revision=protocol_revision,
            attributes={
                "run_result": "UNKNOWN",
                "reason": "crash_after_backend_success_before_response_record",
                "effect_count": final["effect_count"],
            },
        )
        store.finalize_run(run_id, state="ERROR", result="UNKNOWN")
        return {
            "run_id": run_id,
            "logical_action_id": action_id,
            "attempt_id": attempt_records[0]["attempt_id"],
            "request_id": attempt_records[0]["request_id"],
            "effect_id": effect_id,
            "result": "UNKNOWN",
            "error": "crash_after_backend_success_before_response_record",
            "baseline": baseline,
            "final": final,
            "attempts": attempt_records,
        }
    baseline_effects = int(baseline.get("effect_count", 0))
    delta_effects = int(final["effect_count"]) - baseline_effects
    delta_amount = int(final["total_amount_minor"]) - int(baseline.get("total_amount_minor", 0))
    terminal_outcomes = {
        "COMMITTED",
        "FAILED_CONFIRMED",
        "CANCELLED_BEFORE_COMMIT",
        "NOT_DISPATCHED",
    }
    # The baseline may be UNKNOWN because the read-only reader cannot prove
    # "no dispatch" before the worker starts. Its effect count is still the
    # scoped pre-run observation; only the final verdict requires authoritative
    # terminal evidence.
    authoritative = (
        final.get("confidence") in {"HIGH", "MEDIUM"} and final.get("outcome") in terminal_outcomes
    )
    provider_attributes: dict[str, Any] = {
        "effect_count": delta_effects,
        "total_amount_minor": delta_amount,
        "baseline_effect_count": baseline_effects,
    }
    if attempts > 1:
        provider_attributes["attempt_count"] = attempts
        provider_attributes["expected_effect_count"] = expected_effect_count
        provider_attributes["duplicate_effect_count"] = max(0, delta_effects)
        provider_attributes["concurrent"] = concurrent
    if authoritative:
        provider_event = (
            "provider.effect.committed" if delta_effects > 0 else "provider.effect.rejected"
        )
        store.append_event(
            run_id,
            event_type=provider_event,
            source_component="payment_simulator",
            attempt_origin="AGENT",
            link_method="CONTRACT",
            confidence=final["confidence"],
            logical_action_id=action_id,
            attempt_id=attempt_records[0]["attempt_id"],
            mcp_request_record_id=attempt_records[0]["request_id"],
            jsonrpc_request_id=attempt_records[0]["jsonrpc_id"],
            effect_id=effect_id if delta_effects > 0 else None,
            protocol_revision=protocol_revision,
            attributes=provider_attributes,
        )
    else:
        store.append_event(
            run_id,
            event_type="custom.provider.effect.unknown",
            source_component="payment_simulator",
            attempt_origin="AGENT",
            link_method="UNKNOWN",
            confidence="UNKNOWN",
            logical_action_id=action_id,
            attempt_id=attempt_records[0]["attempt_id"],
            mcp_request_record_id=attempt_records[0]["request_id"],
            jsonrpc_request_id=attempt_records[0]["jsonrpc_id"],
            protocol_revision=protocol_revision,
            attributes={
                **provider_attributes,
                "outcome": final.get("outcome"),
                "confidence": final.get("confidence"),
            },
        )
    expected_amount = int(initial_state["amount_minor"]) * expected_effect_count
    if not authoritative:
        verdict = "UNKNOWN"
    elif delta_effects == expected_effect_count and delta_amount == expected_amount:
        verdict = "PASS"
    else:
        verdict = "FAIL"
    finalized_attributes: dict[str, Any] = {
        "run_result": verdict,
        "effect_count": final["effect_count"],
    }
    if attempts > 1:
        finalized_attributes["attempt_count"] = attempts
        finalized_attributes["duplicate_effect_count"] = max(0, delta_effects)
        finalized_attributes["concurrent"] = concurrent
    store.append_event(
        run_id,
        event_type="run.finalized",
        source_component="orchestrator",
        attempt_origin="AGENT",
        link_method="EXPLICIT",
        confidence="HIGH",
        logical_action_id=action_id,
        protocol_revision=protocol_revision,
        attributes=finalized_attributes,
    )
    store.finalize_run(run_id, state="COMPLETED", result=verdict)
    return {
        "run_id": run_id,
        "logical_action_id": action_id,
        "attempt_id": attempt_records[0]["attempt_id"],
        "request_id": attempt_records[0]["request_id"],
        "effect_id": effect_id,
        "result": verdict,
        "baseline": baseline,
        "final": final,
        "attempts": attempt_records,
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
