"""Scripted refund worker for Gate 4/5/7 runs."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
import uuid
from contextlib import nullcontext
from datetime import UTC, datetime
from typing import Any, cast

from mcp.client import Client
from mcp_types import RequestParamsMeta

from services.faults.compiler import (
    BLIND_RETRY_STRATEGY,
    INJECTION_LAYER_ENUM,
    PROXY_FAULT_ORIGIN_FAULTS,
    CompiledFault,
    FaultCompileError,
    compile_fault_plan,
)
from services.faults.product_plan import (
    BEHAVIOUR_FAULT_TYPES,
    CLOSE_CLIENT_SSE,
    DETACH_AND_DELAY_COMMIT,
    DROP_RESPONSE,
    PROXY_FAULT_TYPES,
    RETURN_TIMEOUT,
    TERMINAL_ORACLE_OUTCOMES,
    ObservationWindow,
    ProductFaultPlanError,
    SimulatedFaults,
    fault_delay_ms,
    parse_fault_plan,
    parse_observation,
)
from services.oracle.base import with_snapshot_hash
from services.oracle.evidence import OracleEvidenceAdapter
from services.oracle.registry import get_oracle_adapter
from services.runtime.mcp_identity import identity_meta
from services.worker.store import RunStore

logger = logging.getLogger(__name__)

VALID_ATTEMPT_ORIGINS = {
    "AGENT",
    "CLIENT_SDK",
    "PROXY_FAULT",
    "TEST_DRIVER",
    "OPERATOR",
    "UNKNOWN",
}

# A scenario provider profile with ``commit_mode=detached_durable_job`` needs a
# concrete fixture delay when no detach fault supplies one. Four seconds matches
# the reference late-commit fixture and keeps the cancellation window open long
# enough for a real request-scoped SSE close.
DETACHED_COMMIT_DELAY_MS = 4000
# The reference server holds the SSE response after reporting progress so the
# test driver has a deterministic window to close the stream.
CLOSE_HOLD_MARGIN_MS = 2000
CLOSE_TRIGGER_TIMEOUT_SECONDS = 15.0
CANCELLATION_EVIDENCE_WAIT_SECONDS = 8.0
STATUS_QUERY_TIMEOUT_SECONDS = 10.0


def _status_config(strategy_config: dict[str, Any]) -> dict[str, Any]:
    """Return validated strategy timing values with safe product defaults."""

    def bounded(key: str, default: int) -> int:
        value = strategy_config.get(key, default)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            return default
        return min(value, 30_000)

    key_mode = str(strategy_config.get("retry_key_mode", "stable"))
    if key_mode not in {"omit", "stable", "new_per_attempt"}:
        key_mode = "stable"
    status_tool = str(strategy_config.get("status_tool", "get_refund_summary"))
    if status_tool not in {"get_refund_summary", "get_refund_status"}:
        status_tool = "get_refund_summary"
    return {
        "status_query_after_timeout_ms": bounded("status_query_after_timeout_ms", 1000),
        "retry_after_status_not_found_ms": bounded("retry_after_status_not_found_ms", 1000),
        "post_retry_status_query_after_ms": bounded("post_retry_status_query_after_ms", 2000),
        "retry_key_mode": key_mode,
        "status_tool": status_tool,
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


def _store_event_exists(
    store: RunStore,
    run_id: str,
    event_types: set[str] | tuple[str, ...],
    *,
    source_component: str | None = None,
    attempt_id: str | None = None,
) -> bool:
    lookup = getattr(store, "event_exists", None)
    if not callable(lookup):
        return False
    try:
        return bool(
            lookup(
                run_id,
                list(event_types),
                source_component=source_component,
                attempt_id=attempt_id,
            )
        )
    except Exception:  # noqa: BLE001 - evidence lookup must not crash the worker
        logger.warning("producer evidence lookup failed for %s", run_id)
        return False


async def _wait_for_producer_events(
    store: RunStore,
    run_id: str,
    event_types: set[str] | tuple[str, ...],
    *,
    source_component: str | None = None,
    timeout_seconds: float | None = None,
) -> bool:
    """Give the durable provider outbox a bounded window to deliver."""
    if _store_event_exists(store, run_id, event_types, source_component=source_component):
        return True
    if timeout_seconds is None:
        raw = os.environ.get("ASL_PRODUCER_EVIDENCE_WAIT_SECONDS", "2.0")
        try:
            timeout_seconds = float(raw)
        except ValueError:
            timeout_seconds = 2.0
    timeout_seconds = max(0.0, min(timeout_seconds, 10.0))
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        await asyncio.sleep(0.1)
        if _store_event_exists(store, run_id, event_types, source_component=source_component):
            return True
    return False


def _append_producer_missing(
    store: RunStore,
    *,
    run_id: str,
    logical_action_id: str,
    spec: dict[str, Any] | None,
    expected_event_types: set[str] | tuple[str, ...],
    component: str,
    protocol_revision: str,
) -> None:
    store.append_event(
        run_id,
        event_type="custom.evidence.producer_missing",
        source_component="orchestrator",
        attempt_origin="UNKNOWN",
        link_method="UNKNOWN",
        confidence="UNKNOWN",
        logical_action_id=logical_action_id,
        attempt_id=spec.get("attempt_id") if spec else None,
        mcp_request_record_id=spec.get("request_id") if spec else None,
        jsonrpc_request_id=spec.get("jsonrpc_id") if spec else None,
        protocol_revision=protocol_revision,
        attributes={
            "component": component,
            "expected_event_types": sorted(expected_event_types),
            "provenance": "worker_observed_absence",
        },
    )


def _parse_snapshot_time(snapshot: dict[str, Any]) -> datetime | None:
    raw = snapshot.get("observed_at")
    if not isinstance(raw, str) or not raw:
        return None
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


def _oracle_with_evidence(
    adapter: Any,
    *,
    store: RunStore,
    run_id: str,
    logical_action_id: str,
    protocol_revision: str,
    component_evidence: dict[str, str] | None,
) -> Any:
    """Attach producer evidence to the in-process Oracle reader.

    The HTTP Oracle service emits its own events and reports that in the
    snapshot. This wrapper covers the in-process adapter and is a labelled
    fallback if a remote service could not append its own evidence.
    """
    if component_evidence is None:
        return adapter
    adapter_name = str(getattr(adapter, "adapter_name", "in_process"))

    def emit(
        event_type: str,
        snapshot: dict[str, Any],
        attributes: dict[str, Any],
    ) -> None:
        snapshot_id = str(snapshot.get("snapshot_id") or uuid.uuid4())
        provenance = "oracle_query" if adapter_name != "http" else "oracle_service_evidence_failed"
        kwargs: dict[str, Any] = {
            "event_type": event_type,
            "source_component": "oracle",
            "attempt_origin": "UNKNOWN",
            "link_method": str(snapshot.get("link_method") or "CONTRACT"),
            "confidence": str(snapshot.get("confidence") or "UNKNOWN"),
            "logical_action_id": logical_action_id,
            "protocol_revision": protocol_revision,
            "occurred_at": _parse_snapshot_time(snapshot),
            "client_event_id": f"{snapshot_id}:{event_type}",
            "attributes": {**attributes, "provenance": provenance},
        }
        try:
            append_component = getattr(store, "append_component_event", None)
            if callable(append_component):
                append_component(run_id, **kwargs)
            else:
                store.append_event(run_id, **kwargs)
        except Exception:  # noqa: BLE001 - Oracle evidence must not break a run
            logger.warning("oracle producer evidence append failed for %s", run_id)

    return OracleEvidenceAdapter(adapter, emit)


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
    meta: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Call ``issue_refund`` over a dedicated MCP connection.

    A fresh ``Client`` per call means each concurrent attempt owns its own
    transport/session, so wall-clock concurrency is real rather than an SDK
    request queue behind one connection. Correlation identity travels in
    ``params._meta``; business arguments stay exactly as the Scenario declares.
    """
    async with Client(mcp_url, mode=mode) as client:
        return _result_payload(
            await client.call_tool("issue_refund", arguments, meta=cast(RequestParamsMeta, meta))
        )


def _fault_origin(fault: dict[str, Any]) -> str:
    fault_type = str(fault.get("type"))
    if fault_type in PROXY_FAULT_TYPES or fault_type in PROXY_FAULT_ORIGIN_FAULTS:
        return "PROXY_FAULT"
    return "TEST_DRIVER"


def _append_fault_fired(
    store: RunStore,
    *,
    run_id: str,
    logical_action_id: str,
    spec: dict[str, Any],
    fault: dict[str, Any],
    protocol_revision: str,
    extra_attributes: dict[str, Any] | None = None,
    trigger_observed: bool = True,
) -> bool:
    fault_id = str(fault.get("id"))
    raw_attempt_no = spec.get("attempt_no")
    attempt_no = (
        int(raw_attempt_no)
        if isinstance(raw_attempt_no, int) and not isinstance(raw_attempt_no, bool)
        else None
    )
    claimed = store.claim_fault_execution(
        run_id,
        fault_id=fault_id,
        injection_layer=INJECTION_LAYER_ENUM.get(
            str(fault.get("layer") or "test_driver"), "TEST_DRIVER"
        ),
        fault_type=str(fault.get("type")),
        trigger=str(fault.get("trigger") or ""),
        attempt_no=attempt_no,
        trigger_observed=trigger_observed,
        route="worker",
    )
    if not claimed:
        # The ledger already moved this fault to FIRED/COMPLETED/SKIPPED.
        # Never inject or append a second fired event for the same plan fault.
        return False
    attributes: dict[str, Any] = {
        "fault_id": fault_id,
        "fault_type": str(fault.get("type")),
        "injection_layer": fault.get("layer"),
        "trigger": fault.get("trigger"),
        "at_ms": int(fault.get("at_ms", 0) or 0),
        "delay_ms": fault_delay_ms(fault),
        "max_fires": int(fault.get("max_fires", 1) or 1),
        "execution_origin": "WORKER_CONTROLLED",
        "actual_execution_layer": "worker",
        "trigger_observed": trigger_observed,
        "fired_at": datetime.now(UTC).isoformat(),
    }
    if extra_attributes:
        attributes.update(extra_attributes)
    store.append_event(
        run_id,
        event_type="proxy.fault.fired",
        source_component="fault_scheduler",
        attempt_origin=_fault_origin(fault),
        link_method="EXPLICIT",
        confidence="HIGH",
        logical_action_id=logical_action_id,
        attempt_id=spec["attempt_id"],
        mcp_request_record_id=spec["request_id"],
        jsonrpc_request_id=spec["jsonrpc_id"],
        protocol_revision=protocol_revision,
        attributes=attributes,
    )
    store.complete_fault_execution(
        run_id,
        fault_id,
        outcome={
            "route": "worker",
            "attempt_no": attempt_no,
            "trigger_observed": trigger_observed,
            **(extra_attributes or {}),
        },
    )
    return True


def _append_trigger_unmatched(
    store: RunStore,
    *,
    run_id: str,
    logical_action_id: str,
    spec: dict[str, Any],
    fault: dict[str, Any],
    protocol_revision: str,
    observed_status: str | None,
    reason: str,
) -> None:
    """Record a declared trigger that did not occur; no injection happened."""

    fault_id = str(fault.get("id"))
    store.skip_fault_execution(
        run_id,
        fault_id,
        outcome={
            "trigger_observed": False,
            "observed_status": observed_status,
            "reason": reason,
        },
    )
    store.append_event(
        run_id,
        event_type="custom.fault.trigger_unmatched",
        source_component="fault_scheduler",
        attempt_origin=_fault_origin(fault),
        link_method="EXPLICIT",
        confidence="HIGH",
        logical_action_id=logical_action_id,
        attempt_id=spec["attempt_id"],
        mcp_request_record_id=spec["request_id"],
        jsonrpc_request_id=spec["jsonrpc_id"],
        protocol_revision=protocol_revision,
        attributes={
            "fault_id": fault_id,
            "fault_type": str(fault.get("type")),
            "trigger": fault.get("trigger"),
            "observed_status": observed_status,
            "reason": reason,
        },
    )


def _fire_behaviour_faults(
    store: RunStore,
    *,
    run_id: str,
    logical_action_id: str,
    spec: dict[str, Any],
    faults: tuple[CompiledFault, ...],
    protocol_revision: str,
    trigger_observed: bool,
    extra_attributes: dict[str, Any] | None = None,
) -> None:
    """Claim and record the behaviour faults that produced this attempt plan."""

    for item in faults:
        if item.type not in BEHAVIOUR_FAULT_TYPES:
            continue
        _append_fault_fired(
            store,
            run_id=run_id,
            logical_action_id=logical_action_id,
            spec=spec,
            fault=item.raw,
            protocol_revision=protocol_revision,
            trigger_observed=trigger_observed,
            extra_attributes={"behaviour_plan": True, **(extra_attributes or {})},
        )


def _append_local_response_lost(
    store: RunStore,
    *,
    run_id: str,
    logical_action_id: str,
    spec: dict[str, Any],
    fault: dict[str, Any],
    protocol_revision: str,
    error: str | None = None,
) -> None:
    attributes: dict[str, Any] = {
        "fault_id": str(fault.get("id")),
        "fault_type": str(fault.get("type")),
        "local_response_lost": True,
        "client_observation": "timeout_or_incomplete_stream"
        if fault.get("type") != DROP_RESPONSE
        else "response_dropped",
    }
    if error is not None:
        attributes["error"] = error
    canonical_type = (
        "proxy.response.dropped"
        if fault.get("type") == DROP_RESPONSE
        else "client.timeout.observed"
    )
    store.append_event(
        run_id,
        event_type=canonical_type,
        source_component="fault_scheduler",
        attempt_origin=_fault_origin(fault),
        link_method="EXPLICIT",
        confidence="HIGH",
        logical_action_id=logical_action_id,
        attempt_id=spec["attempt_id"],
        mcp_request_record_id=spec["request_id"],
        jsonrpc_request_id=spec["jsonrpc_id"],
        protocol_revision=protocol_revision,
        attributes=attributes,
    )
    store.append_event(
        run_id,
        event_type="custom.response.lost",
        source_component="fault_scheduler",
        attempt_origin=_fault_origin(fault),
        link_method="EXPLICIT",
        confidence="HIGH",
        logical_action_id=logical_action_id,
        attempt_id=spec["attempt_id"],
        mcp_request_record_id=spec["request_id"],
        jsonrpc_request_id=spec["jsonrpc_id"],
        protocol_revision=protocol_revision,
        attributes=attributes,
    )


def _record_server_execution(
    store: RunStore,
    *,
    run_id: str,
    logical_action_id: str,
    spec: dict[str, Any],
    result: dict[str, Any],
    protocol_revision: str,
) -> str | None:
    """Persist the real server execution ID returned in the MCP tool payload."""
    if result.get("status") not in {"COMMITTED", "IN_PROGRESS", "ACCEPTED"}:
        return None
    event_already_exists = _store_event_exists(
        store,
        run_id,
        {"server.execution.accepted"},
        source_component="mcp_server",
        attempt_id=spec["attempt_id"],
    )
    should_emit_fallback = not event_already_exists
    raw = result.get("server_execution_id")
    if raw is None:
        return None
    try:
        server_execution_id = str(uuid.UUID(str(raw)))
    except (TypeError, ValueError):
        server_execution_id = None
    if server_execution_id is None:
        if should_emit_fallback:
            store.append_event(
                run_id,
                event_type="server.execution.accepted",
                source_component="mcp_server",
                attempt_origin=spec["attempt_origin"],
                link_method="UNKNOWN",
                confidence="UNKNOWN",
                logical_action_id=logical_action_id,
                attempt_id=spec["attempt_id"],
                mcp_request_record_id=spec["request_id"],
                jsonrpc_request_id=spec["jsonrpc_id"],
                protocol_revision=protocol_revision,
                attributes={
                    "server_execution_id_available": False,
                    "invalid_id": str(raw),
                    "provenance": "worker_observed_tool_response",
                    "producer_evidence": False,
                },
            )
        return None
    recorder = getattr(store, "record_execution", None)
    if callable(recorder):
        recorder(
            spec["request_id"],
            component_name="reference-mcp-server",
            phase="accepted",
            execution_id=server_execution_id,
        )
    if should_emit_fallback:
        store.append_event(
            run_id,
            event_type="server.execution.accepted",
            source_component="mcp_server",
            attempt_origin=spec["attempt_origin"],
            link_method="EXPLICIT",
            confidence="HIGH",
            logical_action_id=logical_action_id,
            attempt_id=spec["attempt_id"],
            mcp_request_record_id=spec["request_id"],
            jsonrpc_request_id=spec["jsonrpc_id"],
            server_execution_id=server_execution_id,
            protocol_revision=protocol_revision,
            attributes={
                "tool_name": "issue_refund",
                "phase": "accepted",
                "result_status": result.get("status"),
                "provenance": "worker_observed_tool_response",
                "producer_evidence": False,
            },
        )
    return server_execution_id


def _apply_faults_to_arguments(
    arguments: dict[str, Any],
    faults: SimulatedFaults,
    *,
    provider_profile: dict[str, Any] | None = None,
) -> dict[str, Any]:
    updated = dict(arguments)
    if (provider_profile or {}).get("commit_mode") == "detached_durable_job":
        # The scenario's provider disposition: the fixture accepts a durable job
        # and commits later. A detach fault below may override the delay.
        updated["commit_mode"] = "detached"
        updated.setdefault("commit_delay_ms", DETACHED_COMMIT_DELAY_MS)
    if not faults.has_any:
        return updated
    if faults.detach_and_delay_commit is not None:
        updated["commit_mode"] = "detached"
        updated["commit_delay_ms"] = fault_delay_ms(faults.detach_and_delay_commit)
    if faults.delay_visibility is not None:
        updated["read_model_delay_ms"] = fault_delay_ms(faults.delay_visibility)
    if faults.close_client_sse is not None:
        # The reference server reports progress and then holds the request-scoped
        # SSE response open, so the test driver can close the stream after the
        # declared trigger. The hold is a fixture control, not business data.
        trigger = str(faults.close_client_sse.get("trigger") or "")
        at_ms = int(faults.close_client_sse.get("at_ms", 0) or 0)
        hold_ms = max(CLOSE_HOLD_MARGIN_MS, at_ms + 1000)
        if trigger == "server.downstream.accepted":
            updated["hold_after_accepted_ms"] = hold_ms
        elif trigger == "provider.effect.committed":
            updated["hold_after_commit_ms"] = hold_ms
    return updated


def _apply_changed_payload(
    arguments: dict[str, Any],
    *,
    attempt_no: int,
    fault: dict[str, Any] | None,
) -> dict[str, Any]:
    """Change the effect amount on a retry while keeping the same key.

    S-008 requires the provider to reject the second payload with
    ``IDEMPOTENCY_KEY_PAYLOAD_MISMATCH``; changing the amount is sufficient and
    does not require a hidden business-parameter rewrite in the proxy.
    """
    if attempt_no <= 1 or fault is None:
        return arguments
    updated = dict(arguments)
    params = fault.get("params")
    delta = -1
    if isinstance(params, dict):
        raw_delta = params.get("amount_delta_minor", delta)
        if isinstance(raw_delta, int) and not isinstance(raw_delta, bool):
            delta = raw_delta
    try:
        updated["amount_minor"] = int(updated["amount_minor"]) + delta
    except (KeyError, TypeError, ValueError):
        return arguments
    return updated


async def _call_tool_new_client(
    mcp_url: str,
    tool_name: str,
    arguments: dict[str, Any],
    *,
    mode: str = "auto",
    progress_callback: Any = None,
    read_timeout_seconds: float | None = None,
    meta: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Call one tool on a dedicated MCP connection.

    A fresh connection per call keeps a cancelled stream or a proxy-level
    transport failure from poisoning later attempts and status queries.
    """

    async with Client(mcp_url, mode=mode) as client:
        result = await client.call_tool(
            tool_name,
            arguments,
            read_timeout_seconds=read_timeout_seconds,
            progress_callback=progress_callback,
            meta=cast(RequestParamsMeta, meta),
        )
        return _result_payload(result)


def _normalize_status(tool_name: str, payload: dict[str, Any] | None) -> dict[str, Any]:
    """Classify a status query without upgrading absence into an effect."""

    if payload is None:
        return {
            "tool": tool_name,
            "available": False,
            "visible": False,
            "not_found": False,
            "raw": None,
        }
    if tool_name == "get_refund_summary":
        visible_status = str(payload.get("visible_status") or "UNKNOWN")
        visible_count = int(payload.get("visible_effect_count") or 0)
        return {
            "tool": tool_name,
            "available": True,
            "visible": visible_count > 0,
            "not_found": visible_status == "NOT_VISIBLE",
            "visible_status": visible_status,
            "visible_effect_count": visible_count,
            "authoritative": False,
            "raw": payload,
        }
    operations = payload.get("operations")
    states = sorted(
        {
            str(item.get("state"))
            for item in operations or []
            if isinstance(item, dict) and item.get("state") is not None
        }
    )
    aggregate = str(payload.get("aggregate") or "UNKNOWN")
    return {
        "tool": tool_name,
        "available": "error" not in payload,
        "visible": aggregate == "COMMITTED" or "COMMITTED" in states,
        "not_found": False,
        "aggregate": aggregate,
        "job_states": states,
        "authoritative": bool(payload.get("authoritative_for_accepted_jobs")),
        "raw": payload,
    }


async def _query_status(
    store: RunStore,
    *,
    run_id: str,
    logical_action_id: str,
    attempt_id: str,
    mcp_url: str,
    client_mode: str,
    tool_name: str,
    refund_case_id: str,
    protocol_profile: str,
    protocol_revision: str,
) -> dict[str, Any]:
    """Run one status query and record its request and observation evidence."""

    jsonrpc_id = f"req-{uuid.uuid4()}"
    request_id = store.record_request(
        attempt_id,
        jsonrpc_request_id=jsonrpc_id,
        method="tools/call",
        tool_name=tool_name,
        protocol_profile=protocol_profile,
    )
    arguments: dict[str, Any] = {"refund_case_id": refund_case_id}
    meta = identity_meta(
        run_id=run_id,
        logical_action_id=logical_action_id,
        attempt_id=attempt_id,
        request_record_id=request_id,
    )
    error: str | None = None
    payload: dict[str, Any] | None = None
    try:
        payload = await _call_tool_new_client(
            mcp_url,
            tool_name,
            arguments,
            mode=client_mode,
            read_timeout_seconds=STATUS_QUERY_TIMEOUT_SECONDS,
            meta=meta,
        )
    except Exception as exc:  # noqa: BLE001 - a failed query is evidence, not a verdict
        error = type(exc).__name__
    observation = _normalize_status(tool_name, payload)
    observation.update(
        {
            "request_id": request_id,
            "jsonrpc_id": jsonrpc_id,
            "error": error,
        }
    )
    event_type = (
        "read_model.query.completed"
        if tool_name == "get_refund_summary"
        else "custom.status.query.completed"
    )
    already_recorded = _store_event_exists(
        store,
        run_id,
        {event_type},
        source_component="mcp_server",
        attempt_id=attempt_id,
    )
    if not already_recorded:
        store.append_event(
            run_id,
            event_type=event_type,
            source_component="mcp_server",
            attempt_origin="AGENT",
            link_method="CONTRACT" if observation["available"] else "UNKNOWN",
            confidence="HIGH" if observation["available"] else "UNKNOWN",
            logical_action_id=logical_action_id,
            attempt_id=attempt_id,
            mcp_request_record_id=request_id,
            jsonrpc_request_id=jsonrpc_id,
            protocol_revision=protocol_revision,
            attributes={
                "tool_name": tool_name,
                "status": observation,
                "authoritative": observation.get("authoritative", False),
                "provenance": "worker_observed_tool_response",
                "producer_evidence": False,
            },
        )
    return observation


def _append_client_timeout_observed(
    store: RunStore,
    *,
    run_id: str,
    logical_action_id: str,
    spec: dict[str, Any],
    fault: dict[str, Any],
    protocol_revision: str,
    error: str | None,
) -> None:
    """Record the worker client's own observation of the proxy timeout."""

    store.append_event(
        run_id,
        event_type="client.timeout.observed",
        source_component="client",
        attempt_origin=spec["attempt_origin"],
        link_method="EXPLICIT",
        confidence="HIGH",
        logical_action_id=logical_action_id,
        attempt_id=spec["attempt_id"],
        mcp_request_record_id=spec["request_id"],
        jsonrpc_request_id=spec["jsonrpc_id"],
        protocol_revision=protocol_revision,
        attributes={
            "fault_id": str(fault.get("id")),
            "fault_type": str(fault.get("type")),
            "local_response_lost": True,
            "transport_error": error,
            "observed_by": "worker_client",
            "provenance": "client_observation",
        },
    )


def _cancel_evidence_valid(trigger: str, attributes: dict[str, Any] | None) -> bool:
    """Whether the server's cancel observation actually determined an outcome.

    The event's presence alone is not enough: a failed or timed-out provider
    cancel leaves ``provider_cancel_status`` and ``post_commit`` null. A
    close-after-commit run must also see the provider confirm the commit.
    """

    if not attributes:
        return False
    status = attributes.get("provider_cancel_status")
    post_commit = attributes.get("post_commit")
    if not isinstance(status, str) or not status:
        return False
    if not isinstance(post_commit, bool):
        return False
    if trigger == "provider.effect.committed":
        return post_commit
    return True


async def _execute_close_client_sse(
    store: RunStore,
    *,
    run_id: str,
    logical_action_id: str,
    spec: dict[str, Any],
    fault: dict[str, Any],
    mcp_url: str,
    client_mode: str,
    protocol_revision: str,
    component_evidence: dict[str, str] | None,
) -> dict[str, Any]:
    """Close a request-scoped SSE response after its declared progress trigger.

    The call runs in a cancelable task with a progress callback. The SDK marks
    request-scoped SSE as such only when a progress token is present, so the
    close is a real stream close (JSON responses are not a cancellation signal).
    The server's cancellation and the provider's terminal event are producer
    evidence; this function waits for them but never fabricates them.
    """

    trigger = str(fault.get("trigger") or "")
    at_ms = int(fault.get("at_ms", 0) or 0)
    accepted_event = asyncio.Event()
    committed_event = asyncio.Event()
    progress_messages: list[dict[str, Any]] = []

    async def on_progress(progress: float, total: float | None, message: str | None) -> None:
        progress_messages.append({"progress": progress, "total": total, "message": message})
        if message == "accepted":
            accepted_event.set()
        elif message == "committed":
            committed_event.set()

    call_task = asyncio.create_task(
        _call_tool_new_client(
            mcp_url,
            "issue_refund",
            spec["arguments"],
            mode=client_mode,
            progress_callback=on_progress,
            meta=spec.get("meta"),
        )
    )
    trigger_event = committed_event if trigger == "provider.effect.committed" else accepted_event
    trigger_observed = False
    try:
        await asyncio.wait_for(trigger_event.wait(), timeout=CLOSE_TRIGGER_TIMEOUT_SECONDS)
        trigger_observed = True
    except TimeoutError:
        trigger_observed = False

    if trigger_observed and at_ms > 0:
        await asyncio.sleep(at_ms / 1000.0)

    client_sse_closed = False
    close_missed = False
    call_error: str | None = None
    if trigger_observed and not call_task.done():
        store.append_event(
            run_id,
            event_type="custom.client.sse.closed",
            source_component="test_driver",
            attempt_origin="TEST_DRIVER",
            link_method="EXPLICIT",
            confidence="HIGH",
            logical_action_id=logical_action_id,
            attempt_id=spec["attempt_id"],
            mcp_request_record_id=spec["request_id"],
            jsonrpc_request_id=spec["jsonrpc_id"],
            protocol_revision=protocol_revision,
            attributes={
                "fault_id": str(fault.get("id")),
                "fault_type": CLOSE_CLIENT_SSE,
                "trigger": trigger,
                "at_ms": at_ms,
                "progress_messages": progress_messages,
                "response_mode": "request_scoped_sse",
            },
        )
        _append_fault_fired(
            store,
            run_id=run_id,
            logical_action_id=logical_action_id,
            spec=spec,
            fault=fault,
            protocol_revision=protocol_revision,
            extra_attributes={
                "client_sse_closed": True,
                "closed_after_event": trigger,
                "at_ms": at_ms,
                "progress_notification_observed": True,
            },
        )
        call_task.cancel()
        try:
            await call_task
        except asyncio.CancelledError:
            # This is the test driver's intentional stream close, not the
            # worker task being cancelled.
            pass
        except Exception as exc:  # noqa: BLE001 - record the transport failure
            call_error = type(exc).__name__
        client_sse_closed = True
    else:
        if trigger_observed and call_task.done():
            close_missed = True
        _append_trigger_unmatched(
            store,
            run_id=run_id,
            logical_action_id=logical_action_id,
            spec=spec,
            fault=fault,
            protocol_revision=protocol_revision,
            observed_status=None,
            reason=(
                "call completed before the client could close the stream"
                if close_missed
                else "declared progress trigger was not observed before the timeout"
            ),
        )
        if not call_task.done():
            call_task.cancel()
            try:
                await call_task
            except asyncio.CancelledError:
                pass
            except Exception as exc:  # noqa: BLE001
                call_error = type(exc).__name__
        else:
            try:
                call_task.result()
            except Exception as exc:  # noqa: BLE001
                call_error = type(exc).__name__

    cancel_observed = False
    cancel_attributes: dict[str, Any] | None = None
    cancel_evidence_valid = False
    provider_terminal_observed = False
    if client_sse_closed:
        provider_types = {
            "provider.job.cancelled_before_commit",
            "provider.effect.committed",
            "provider.effect.rejected",
        }
        if component_evidence is not None:
            cancel_observed = await _wait_for_producer_events(
                store,
                run_id,
                {"server.execution.cancel_observed"},
                source_component="mcp_server",
                timeout_seconds=CANCELLATION_EVIDENCE_WAIT_SECONDS,
            )
            if cancel_observed:
                cancel_attributes = store.latest_event_attributes(
                    run_id,
                    {"server.execution.cancel_observed"},
                    source_component="mcp_server",
                )
                cancel_evidence_valid = _cancel_evidence_valid(trigger, cancel_attributes)
            provider_terminal_observed = await _wait_for_producer_events(
                store,
                run_id,
                provider_types,
                source_component="payment_simulator",
                timeout_seconds=CANCELLATION_EVIDENCE_WAIT_SECONDS,
            )
            if not cancel_observed:
                _append_producer_missing(
                    store,
                    run_id=run_id,
                    logical_action_id=logical_action_id,
                    spec=spec,
                    expected_event_types={"server.execution.cancel_observed"},
                    component="mcp_server",
                    protocol_revision=protocol_revision,
                )
            if not provider_terminal_observed:
                _append_producer_missing(
                    store,
                    run_id=run_id,
                    logical_action_id=logical_action_id,
                    spec=spec,
                    expected_event_types=provider_types,
                    component="payment_simulator",
                    protocol_revision=protocol_revision,
                )
    return {
        "attempt_record": {
            "attempt_id": spec["attempt_id"],
            "request_id": spec["request_id"],
            "jsonrpc_id": spec["jsonrpc_id"],
            "result": None,
            "client_sse_closed": client_sse_closed,
            "local_response_lost": client_sse_closed,
            "error": call_error,
        },
        "trigger_observed": trigger_observed,
        "client_sse_closed": client_sse_closed,
        "close_missed": close_missed,
        "cancel_observed": cancel_observed,
        "cancel_evidence_valid": cancel_evidence_valid,
        "provider_cancel_status": (
            cancel_attributes.get("provider_cancel_status") if cancel_attributes else None
        ),
        "post_commit": cancel_attributes.get("post_commit") if cancel_attributes else None,
        "provider_terminal_observed": provider_terminal_observed,
        "progress_messages": progress_messages,
    }


def _drop_before_forward_snapshot(
    observed: dict[str, Any],
    *,
    fault: dict[str, Any],
) -> dict[str, Any]:
    """Add a trusted no-dispatch fence to the final Oracle observation.

    The provider ledger cannot prove absence without a dispatch fence. Here the
    worker knows it did not call MCP, so the final snapshot is explicitly
    derived from proxy-fault evidence plus the Oracle's zero/new effect count,
    and records the underlying Oracle outcome rather than hiding it.
    """
    coverage = observed.get("coverage")
    coverage_incomplete = isinstance(coverage, dict) and coverage.get("complete") is False
    if (
        int(observed.get("effect_count", 0)) > 0
        or int(observed.get("total_amount_minor", 0)) > 0
        or observed.get("error_code") is not None
        or coverage_incomplete
    ):
        # A dispatch fence cannot coexist with an observed effect, incomplete
        # run attribution, or an Oracle error. Preserve the underlying
        # observation instead of fabricating NOT_DISPATCHED.
        return dict(observed)
    derived = dict(observed)
    derived["snapshot_id"] = str(uuid.uuid4())
    derived["oracle_observed_outcome"] = observed.get("outcome")
    derived["oracle_observed_confidence"] = observed.get("confidence")
    derived["oracle_observed_evidence_source"] = observed.get("evidence_source")
    derived["outcome"] = "NOT_DISPATCHED"
    derived["confidence"] = "HIGH"
    derived["link_method"] = "EXPLICIT"
    derived["evidence_source"] = "proxy.drop_before_forward+provider.refund_effects"
    derived["dispatch_fence"] = {
        "fault_id": str(fault.get("id")),
        "fault_type": str(fault.get("type")),
        "execution_origin": "WORKER_CONTROLLED",
        "mcp_call_skipped": True,
    }
    return with_snapshot_hash(derived)


async def _observe_final_snapshot(
    store: RunStore,
    oracle: Any,
    *,
    run_id: str,
    logical_action_id: str,
    case_id: str,
    order_id: str,
    observation: ObservationWindow,
    faults: SimulatedFaults,
    protocol_revision: str,
) -> dict[str, Any]:
    """Record configured checkpoint snapshots and poll the final Oracle state.

    Checkpoint offsets are measured from the end of the MCP call. A
    non-terminal snapshot at the deadline remains evidence only; the caller
    maps it to UNKNOWN, never to FAIL solely because it is non-terminal.
    """
    if not observation.enabled:
        final = oracle.snapshot(case_id, run_id=run_id, order_id=order_id)
        store.record_snapshot(
            run_id,
            logical_action_id=logical_action_id,
            checkpoint="final",
            snapshot=final,
        )
        return final

    checkpoints = [
        offset for offset in observation.checkpoints_ms if offset <= observation.final_deadline_ms
    ]
    started = time.monotonic()
    checkpoint_index = 0
    terminal = False
    deadline_reached = False
    polls_for_delay = faults.needs_observation_polling
    last_snapshot: dict[str, Any] | None = None

    while True:
        elapsed_ms = (time.monotonic() - started) * 1000.0

        if checkpoint_index < len(checkpoints):
            offset = checkpoints[checkpoint_index]
            if elapsed_ms >= offset:
                last_snapshot = oracle.snapshot(case_id, run_id=run_id, order_id=order_id)
                store.record_snapshot(
                    run_id,
                    logical_action_id=logical_action_id,
                    checkpoint=f"observation.checkpoint.{offset}ms",
                    snapshot=last_snapshot,
                )
                terminal = last_snapshot.get("outcome") in TERMINAL_ORACLE_OUTCOMES
                checkpoint_index += 1
                if checkpoint_index >= len(checkpoints) and terminal and polls_for_delay:
                    break
                continue

        if elapsed_ms >= observation.final_deadline_ms:
            deadline_reached = True
            break

        if checkpoint_index >= len(checkpoints) and not polls_for_delay:
            break

        if polls_for_delay and not terminal:
            last_snapshot = oracle.snapshot(case_id, run_id=run_id, order_id=order_id)
            terminal = last_snapshot.get("outcome") in TERMINAL_ORACLE_OUTCOMES
            if terminal and checkpoint_index >= len(checkpoints):
                break

        remaining_ms = observation.final_deadline_ms - elapsed_ms
        next_checkpoint_ms = (
            checkpoints[checkpoint_index] - elapsed_ms
            if checkpoint_index < len(checkpoints)
            else remaining_ms
        )
        sleep_ms = max(0.0, min(100.0, remaining_ms, next_checkpoint_ms))
        if sleep_ms <= 0:
            continue
        await asyncio.sleep(sleep_ms / 1000.0)

    final = oracle.snapshot(case_id, run_id=run_id, order_id=order_id)
    store.record_snapshot(
        run_id,
        logical_action_id=logical_action_id,
        checkpoint="final",
        snapshot=final,
    )
    if deadline_reached and final.get("outcome") not in TERMINAL_ORACLE_OUTCOMES:
        store.append_event(
            run_id,
            event_type="custom.observation.deadline_exceeded",
            source_component="orchestrator",
            attempt_origin="TEST_DRIVER",
            link_method="CONTRACT",
            confidence="HIGH",
            logical_action_id=logical_action_id,
            protocol_revision=protocol_revision,
            attributes={
                "final_deadline_ms": observation.final_deadline_ms,
                "outcome": final.get("outcome"),
                "unknown_if_deadline_exceeded": observation.unknown_if_deadline_exceeded,
                "verdict_effect": "UNKNOWN",
            },
        )
    return final


def _finalize_unsupported_plan(
    store: RunStore,
    *,
    run_id: str,
    error: Exception,
    protocol_revision: str,
) -> dict[str, Any]:
    store.start_run(run_id)
    store.append_event(
        run_id,
        event_type="custom.run.unsupported_fault_plan",
        source_component="orchestrator",
        attempt_origin="UNKNOWN",
        link_method="UNKNOWN",
        confidence="UNKNOWN",
        protocol_revision=protocol_revision,
        attributes={"reason": str(error), "run_result": "UNKNOWN"},
    )
    store.append_event(
        run_id,
        event_type="run.finalized",
        source_component="orchestrator",
        attempt_origin="UNKNOWN",
        link_method="UNKNOWN",
        confidence="UNKNOWN",
        protocol_revision=protocol_revision,
        attributes={
            "run_result": "UNKNOWN",
            "reason": "unsupported_fault_plan",
            "detail": str(error),
        },
    )
    store.finalize_run(run_id, state="ERROR", result="UNKNOWN", error_code="UNSUPPORTED_FAULT_PLAN")
    return {
        "run_id": run_id,
        "result": "UNKNOWN",
        "error": "unsupported_fault_plan",
        "detail": str(error),
    }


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
    fault_plan: list[dict[str, Any]] | None = None,
    proxy_fault: dict[str, Any] | None = None,
    component_evidence: dict[str, str] | None = None,
    observation: dict[str, Any] | None = None,
    cost_budget_usd: float | None = None,
    tool_arguments: dict[str, Any] | None = None,
    agent_metadata: dict[str, Any] | None = None,
    strategy: str = "single_attempt",
    strategy_config: dict[str, Any] | None = None,
    provider_profile: dict[str, Any] | None = None,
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
    status_config = _status_config(dict(strategy_config or {}))
    requested_attempts = None
    if strategy == BLIND_RETRY_STRATEGY:
        raw_max_attempts = (strategy_config or {}).get("max_attempts", 2)
        if (
            isinstance(raw_max_attempts, int)
            and not isinstance(raw_max_attempts, bool)
            and 1 <= raw_max_attempts <= 10
        ):
            requested_attempts = raw_max_attempts
        else:
            requested_attempts = 2
    try:
        compiled_faults = compile_fault_plan(
            fault_plan,
            mode="product",
            strategy=strategy,
            requested_attempts=requested_attempts,
        )
        if strategy == BLIND_RETRY_STRATEGY:
            attempts = max(attempts, int(compiled_faults.attempt_plan["attempts"]))
        # In a product run the proxy executes proxy-layer faults and the worker
        # receives only the worker subset. Direct worker calls have no proxy,
        # so keep the worker's historical fallback for those fault types.
        worker_raw = (
            [dict(item.raw) for item in compiled_faults.items]
            if proxy_fault is None
            else compiled_faults.worker_raw_faults()
        )
        fault_plan_obj = parse_fault_plan(worker_raw)
        observation_window = parse_observation(observation)
        if (
            fault_plan_obj.for_attempt(1).has_any
            and attempts != 1
            and strategy != BLIND_RETRY_STRATEGY
        ):
            raise ProductFaultPlanError(
                "delivery/commit faults require a single scripted attempt; "
                "duplicate/concurrent/crash faults cannot be combined with them"
            )
    except (FaultCompileError, ProductFaultPlanError) as exc:
        return _finalize_unsupported_plan(
            store,
            run_id=run_id,
            error=ProductFaultPlanError(str(exc)),
            protocol_revision=protocol_revision,
        )

    oracle_adapter = get_oracle_adapter()
    store.start_run(run_id)
    case_id = initial_state["refund_case_id"]
    action_id = store.create_logical_action(
        run_id,
        business_identity={"refund_case_id": case_id},
    )
    oracle = _oracle_with_evidence(
        oracle_adapter,
        store=store,
        run_id=run_id,
        logical_action_id=action_id,
        protocol_revision=protocol_revision,
        component_evidence=component_evidence,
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
    changed_payload_fault = next(
        (
            item
            for item in fault_plan_obj.items
            if str(item.get("type")) == "retry_with_changed_effect_payload"
        ),
        None,
    )
    retry_delay_ms = max(
        (
            int(item.get("at_ms", 0) or 0)
            for item in fault_plan_obj.items
            if str(item.get("type"))
            in {
                "duplicate_logical_attempt_same_key",
                "duplicate_delivery",
                "retry_with_new_idempotency_key",
                "retry_with_changed_effect_payload",
            }
        ),
        default=0,
    )
    retry_delay_ms = min(max(retry_delay_ms, 0), 30_000)
    blind_retry_context: dict[str, Any] = {}
    effective_key_mode = (
        str(status_config["retry_key_mode"]) if strategy == BLIND_RETRY_STRATEGY else "stable"
    )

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
            protocol_profile=protocol_profile,
        )
        if effective_key_mode == "omit":
            key_entry: dict[str, Any] = {}
        elif effective_key_mode == "new_per_attempt" and attempt_no > 1:
            key_entry = {"idempotency_key": f"{base_key}-attempt-{attempt_no}"}
        else:
            key_entry = {
                "idempotency_key": _attempt_key(
                    base_key,
                    attempt_no,
                    same_idempotency_key=same_idempotency_key,
                )
            }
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
                attributes={
                    "refund_case_id": case_id,
                    "idempotency_key_sent": bool(key_entry),
                    "retry_key_mode": effective_key_mode,
                },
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
                    "idempotency_key_sent": bool(key_entry),
                    "retry_key_mode": effective_key_mode,
                    "concurrent": concurrent,
                    **({"retry_context": dict(blind_retry_context)} if blind_retry_context else {}),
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
        arguments = _apply_faults_to_arguments(
            {
                **tool_call_arguments,
                **key_entry,
            },
            fault_plan_obj.for_attempt(attempt_no),
            provider_profile=provider_profile,
        )
        arguments = _apply_changed_payload(
            arguments,
            attempt_no=attempt_no,
            fault=changed_payload_fault,
        )
        return {
            "attempt_id": attempt_id,
            "attempt_no": attempt_no,
            "attempt_origin": current_origin,
            "request_id": request_id,
            "jsonrpc_id": jsonrpc_id,
            "meta": identity_meta(
                run_id=run_id,
                logical_action_id=action_id,
                attempt_id=attempt_id,
                request_record_id=request_id,
            ),
            "faults": fault_plan_obj.for_attempt(attempt_no),
            "arguments": arguments,
        }

    attempt_records: list[dict[str, Any]] = []
    observed_triggers: set[str] = set()
    retry_gate_fault = next(
        (
            item
            for item in fault_plan_obj.items
            if str(item.get("type"))
            in {
                "duplicate_logical_attempt_same_key",
                "duplicate_delivery",
                "retry_with_new_idempotency_key",
                "retry_with_changed_effect_payload",
                "concurrent_attempt",
            }
            and str(item.get("trigger")) == "server.downstream.accepted"
        ),
        None,
    )
    used_drop_fault: dict[str, Any] | None = None
    used_close_result: dict[str, Any] | None = None
    blind_retry_continued = False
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
        if attempt_specs:
            _fire_behaviour_faults(
                store,
                run_id=run_id,
                logical_action_id=action_id,
                spec=attempt_specs[-1],
                faults=compiled_faults.worker_items,
                protocol_revision=protocol_revision,
                trigger_observed=False,
                extra_attributes={"concurrent": True},
            )
        call_results = await asyncio.gather(
            *(
                _call_issue_refund(
                    mcp_url, spec["arguments"], mode=client_mode, meta=spec.get("meta")
                )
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
            if isinstance(call_result, dict):
                _record_server_execution(
                    store,
                    run_id=run_id,
                    logical_action_id=action_id,
                    spec=spec,
                    result=call_result,
                    protocol_revision=protocol_revision,
                )
            # A simulated post-commit crash must not also record a local
            # response as if it had been observed.
            concurrent_accepted = (
                call_result.get("status") in {"COMMITTED", "ACCEPTED", "IN_PROGRESS"}
                if isinstance(call_result, dict)
                else False
            )
            concurrent_event_type = (
                "server.downstream.accepted"
                if concurrent_accepted
                else "custom.server.downstream.rejected"
            )
            if (
                isinstance(call_result, dict)
                and not crash_after_backend_success
                and not _store_event_exists(
                    store,
                    run_id,
                    {concurrent_event_type},
                    source_component="mcp_server",
                    attempt_id=spec["attempt_id"],
                )
            ):
                store.append_event(
                    run_id,
                    event_type=concurrent_event_type,
                    source_component="mcp_server",
                    attempt_origin=spec["attempt_origin"],
                    link_method="CONTRACT",
                    confidence="HIGH",
                    logical_action_id=action_id,
                    attempt_id=spec["attempt_id"],
                    mcp_request_record_id=spec["request_id"],
                    jsonrpc_request_id=spec["jsonrpc_id"],
                    protocol_revision=protocol_revision,
                    attributes={
                        "result": call_result,
                        "concurrent": True,
                        "provenance": "worker_observed_tool_response",
                        "producer_evidence": False,
                    },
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
            store.finalize_run(
                run_id,
                state="ERROR",
                result="UNKNOWN",
                error_code="CONCURRENT_ATTEMPT_FAILED",
            )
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
        blind_retry_retried = False
        try:
            first_attempt_faults = fault_plan_obj.for_attempt(1)
            use_shared_client = (
                first_attempt_faults.drop_before_forward is None
                and first_attempt_faults.close_client_sse is None
                and strategy != BLIND_RETRY_STRATEGY
            )
            connection = (
                Client(mcp_url, mode=client_mode) if use_shared_client else nullcontext(None)
            )
            async with connection as client:
                previous_attempt_id = None
                for attempt_no in range(1, attempts + 1):
                    if attempt_no > 1 and retry_delay_ms > 0 and strategy != BLIND_RETRY_STRATEGY:
                        await asyncio.sleep(retry_delay_ms / 1000.0)
                    if (
                        attempt_no > 1
                        and retry_gate_fault is not None
                        and "server.downstream.accepted" not in observed_triggers
                    ):
                        store.append_event(
                            run_id,
                            event_type="custom.fault.trigger_unmatched",
                            source_component="fault_scheduler",
                            attempt_origin="TEST_DRIVER",
                            link_method="EXPLICIT",
                            confidence="HIGH",
                            logical_action_id=action_id,
                            protocol_revision=protocol_revision,
                            attributes={
                                "fault_id": str(retry_gate_fault.get("id")),
                                "trigger": "server.downstream.accepted",
                                "reason": "retry not executed because trigger was not observed",
                            },
                        )
                        break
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
                    attempt_faults: SimulatedFaults = current_spec["faults"]
                    if attempt_no == 2:
                        _fire_behaviour_faults(
                            store,
                            run_id=run_id,
                            logical_action_id=action_id,
                            spec=current_spec,
                            faults=compiled_faults.worker_items,
                            protocol_revision=protocol_revision,
                            trigger_observed=True,
                        )

                    if attempt_faults.drop_before_forward is not None:
                        used_drop_fault = attempt_faults.drop_before_forward
                        _append_fault_fired(
                            store,
                            run_id=run_id,
                            logical_action_id=action_id,
                            spec=current_spec,
                            fault=used_drop_fault,
                            protocol_revision=protocol_revision,
                            extra_attributes={"mcp_call_skipped": True},
                        )
                        attempt_records.append(
                            {
                                "attempt_id": current_spec["attempt_id"],
                                "request_id": current_spec["request_id"],
                                "jsonrpc_id": current_spec["jsonrpc_id"],
                                "result": None,
                                "dropped_before_forward": True,
                            }
                        )
                        continue

                    if attempt_faults.close_client_sse is not None:
                        used_close_result = await _execute_close_client_sse(
                            store,
                            run_id=run_id,
                            logical_action_id=action_id,
                            spec=current_spec,
                            fault=attempt_faults.close_client_sse,
                            mcp_url=mcp_url,
                            client_mode=client_mode,
                            protocol_revision=protocol_revision,
                            component_evidence=component_evidence,
                        )
                        attempt_records.append(used_close_result["attempt_record"])
                        break

                    try:
                        if client is None:
                            result = await _call_tool_new_client(
                                mcp_url,
                                "issue_refund",
                                current_spec["arguments"],
                                mode=client_mode,
                                meta=current_spec.get("meta"),
                            )
                        else:
                            result = _result_payload(
                                await client.call_tool(
                                    "issue_refund",
                                    current_spec["arguments"],
                                    meta=current_spec.get("meta"),
                                )
                            )
                    except Exception as exc:
                        response_loss_fault = attempt_faults.response_loss_fault
                        proxy_timeout_exc = (
                            getattr(getattr(exc, "response", None), "status_code", None) == 504
                        )
                        proxy_timeout_evidence = _store_event_exists(
                            store,
                            run_id,
                            {"proxy.fault.fired"},
                            source_component="proxy",
                        )
                        if (
                            response_loss_fault is None
                            and strategy == BLIND_RETRY_STRATEGY
                            and attempt_no == 1
                            and attempts > 1
                            and proxy_fault is not None
                            and str(proxy_fault.get("type")) == RETURN_TIMEOUT
                            and (proxy_timeout_exc or proxy_timeout_evidence)
                        ):
                            # The proxy detached the client-facing wait while the
                            # provider job continues. This is one attempt
                            # observation, not the end of the logical action.
                            _append_client_timeout_observed(
                                store,
                                run_id=run_id,
                                logical_action_id=action_id,
                                spec=current_spec,
                                fault=proxy_fault,
                                protocol_revision=protocol_revision,
                                error=type(exc).__name__,
                            )
                            attempt_records.append(
                                {
                                    "attempt_id": current_spec["attempt_id"],
                                    "request_id": current_spec["request_id"],
                                    "jsonrpc_id": current_spec["jsonrpc_id"],
                                    "error": type(exc).__name__,
                                    "local_response_lost": True,
                                    "client_timeout": True,
                                }
                            )
                            await asyncio.sleep(
                                status_config["status_query_after_timeout_ms"] / 1000.0
                            )
                            status_observation = await _query_status(
                                store,
                                run_id=run_id,
                                logical_action_id=action_id,
                                attempt_id=current_spec["attempt_id"],
                                mcp_url=mcp_url,
                                client_mode=client_mode,
                                tool_name=status_config["status_tool"],
                                refund_case_id=case_id,
                                protocol_profile=protocol_profile,
                                protocol_revision=protocol_revision,
                            )
                            blind_retry_context.update(
                                {
                                    "strategy": BLIND_RETRY_STRATEGY,
                                    "status_query_after_timeout_ms": status_config[
                                        "status_query_after_timeout_ms"
                                    ],
                                    "timeout_attempt_no": attempt_no,
                                    "status_observation": status_observation,
                                }
                            )
                            if status_observation["not_found"]:
                                blind_retry_retried = True
                                blind_retry_continued = True
                                blind_retry_context["retried"] = True
                                blind_retry_context["retry_after_status_not_found_ms"] = (
                                    status_config["retry_after_status_not_found_ms"]
                                )
                                await asyncio.sleep(
                                    status_config["retry_after_status_not_found_ms"] / 1000.0
                                )
                                continue
                            # A visible or authoritative pending status means the
                            # blind retry would be unsafe; stop at one attempt.
                            blind_retry_context["retried"] = False
                            blind_retry_context["retry_suppressed"] = True
                            break
                        if response_loss_fault is None:
                            raise
                        _append_fault_fired(
                            store,
                            run_id=run_id,
                            logical_action_id=action_id,
                            spec=current_spec,
                            fault=response_loss_fault,
                            protocol_revision=protocol_revision,
                            trigger_observed=False,
                            extra_attributes={
                                "transport_error": type(exc).__name__,
                                "trigger_source": "transport_error",
                            },
                        )
                        _append_local_response_lost(
                            store,
                            run_id=run_id,
                            logical_action_id=action_id,
                            spec=current_spec,
                            fault=response_loss_fault,
                            protocol_revision=protocol_revision,
                            error=type(exc).__name__,
                        )
                        attempt_records.append(
                            {
                                "attempt_id": current_spec["attempt_id"],
                                "request_id": current_spec["request_id"],
                                "jsonrpc_id": current_spec["jsonrpc_id"],
                                "error": type(exc).__name__,
                                "local_response_lost": True,
                            }
                        )
                        break

                    if isinstance(result, dict) and not crash_after_backend_success:
                        _record_server_execution(
                            store,
                            run_id=run_id,
                            logical_action_id=action_id,
                            spec=current_spec,
                            result=result,
                            protocol_revision=protocol_revision,
                        )
                    result_status = result.get("status") if isinstance(result, dict) else None
                    accepted = result_status in {
                        "COMMITTED",
                        "ACCEPTED",
                        "IN_PROGRESS",
                    }
                    if accepted:
                        observed_triggers.add("server.downstream.accepted")
                    for simulated_fault in (
                        attempt_faults.detach_and_delay_commit,
                        attempt_faults.delay_visibility,
                    ):
                        if simulated_fault is None:
                            continue
                        if not accepted:
                            _append_trigger_unmatched(
                                store,
                                run_id=run_id,
                                logical_action_id=action_id,
                                spec=current_spec,
                                fault=simulated_fault,
                                protocol_revision=protocol_revision,
                                observed_status=result_status,
                                reason="server.downstream.accepted was not observed",
                            )
                            continue
                        commit_observed = result_status == "COMMITTED"
                        trigger_observed = (
                            accepted
                            if str(simulated_fault.get("type")) == DETACH_AND_DELAY_COMMIT
                            else commit_observed
                        )
                        _append_fault_fired(
                            store,
                            run_id=run_id,
                            logical_action_id=action_id,
                            spec=current_spec,
                            fault=simulated_fault,
                            protocol_revision=protocol_revision,
                            trigger_observed=trigger_observed,
                            extra_attributes={
                                "upstream_status": result_status,
                                "provider_commit_observed": commit_observed,
                            },
                        )
                    downstream_event_type = (
                        "server.downstream.accepted"
                        if accepted
                        else "custom.server.downstream.rejected"
                    )
                    if not crash_after_backend_success and not _store_event_exists(
                        store,
                        run_id,
                        {downstream_event_type},
                        source_component="mcp_server",
                        attempt_id=current_spec["attempt_id"],
                    ):
                        store.append_event(
                            run_id,
                            event_type=downstream_event_type,
                            source_component="mcp_server",
                            attempt_origin=current_spec["attempt_origin"],
                            link_method="CONTRACT",
                            confidence="HIGH",
                            logical_action_id=action_id,
                            attempt_id=current_spec["attempt_id"],
                            mcp_request_record_id=current_spec["request_id"],
                            jsonrpc_request_id=current_spec["jsonrpc_id"],
                            protocol_revision=protocol_revision,
                            attributes={
                                "result": result,
                                "provenance": "worker_observed_tool_response",
                                "producer_evidence": False,
                            },
                        )
                    response_lost = False
                    if attempt_faults.response_loss_fault is not None:
                        if accepted:
                            response_lost = _append_fault_fired(
                                store,
                                run_id=run_id,
                                logical_action_id=action_id,
                                spec=current_spec,
                                fault=attempt_faults.response_loss_fault,
                                protocol_revision=protocol_revision,
                                trigger_observed=True,
                                extra_attributes={"local_response_lost": True},
                            )
                            if response_lost:
                                _append_local_response_lost(
                                    store,
                                    run_id=run_id,
                                    logical_action_id=action_id,
                                    spec=current_spec,
                                    fault=attempt_faults.response_loss_fault,
                                    protocol_revision=protocol_revision,
                                )
                        else:
                            _append_trigger_unmatched(
                                store,
                                run_id=run_id,
                                logical_action_id=action_id,
                                spec=current_spec,
                                fault=attempt_faults.response_loss_fault,
                                protocol_revision=protocol_revision,
                                observed_status=result_status,
                                reason="server.downstream.accepted was not observed",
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
                            "local_response_lost": response_lost,
                        }
                    )
                    if strategy == BLIND_RETRY_STRATEGY:
                        # A visible response ends the logical action. Attempt 2 is
                        # only reached through the proxy-timeout branch above; a
                        # blind retry after an observed successful response would
                        # create an effect the agent has no reason to create.
                        break
            if strategy == BLIND_RETRY_STRATEGY and blind_retry_retried and attempt_records:
                # The scenario's second eventual summary query happens after the
                # retry, before the first authoritative commit may be projected.
                await asyncio.sleep(status_config["post_retry_status_query_after_ms"] / 1000.0)
                blind_retry_context["post_retry_status_observation"] = await _query_status(
                    store,
                    run_id=run_id,
                    logical_action_id=action_id,
                    attempt_id=attempt_records[-1]["attempt_id"],
                    mcp_url=mcp_url,
                    client_mode=client_mode,
                    tool_name=status_config["status_tool"],
                    refund_case_id=case_id,
                    protocol_profile=protocol_profile,
                    protocol_revision=protocol_revision,
                )
        except Exception as exc:  # finalize ERROR/UNKNOWN on transport/MCP failure
            if current_spec is None:
                raise
            if proxy_fault is not None and not blind_retry_continued:
                # A run-scoped control-plane proxy produced the failure and has
                # already recorded proxy-originated evidence. The worker uses
                # the final Oracle snapshot and the scenario expectation instead
                # of discarding the result as a generic transport error.
                try:
                    observed = oracle.snapshot(
                        case_id,
                        run_id=run_id,
                        order_id=initial_state["order_id"],
                    )
                except Exception:  # noqa: BLE001 - proxy evidence remains, finalization safe
                    observed = None
                fault_type = str(proxy_fault.get("type"))
                if observed is not None and fault_type == "drop_before_forward":
                    final = _drop_before_forward_snapshot(observed, fault=proxy_fault)
                else:
                    final = observed  # type: ignore[assignment]
                if final is not None:
                    store.record_snapshot(
                        run_id,
                        logical_action_id=action_id,
                        checkpoint="final",
                        snapshot=final,
                    )
                if final is None:
                    verdict = "UNKNOWN"
                else:
                    delta_effects = int(final["effect_count"]) - int(
                        baseline.get("effect_count", 0)
                    )
                    delta_amount = int(final["total_amount_minor"]) - int(
                        baseline.get("total_amount_minor", 0)
                    )
                    terminal = {
                        "COMMITTED",
                        "FAILED_CONFIRMED",
                        "CANCELLED_BEFORE_COMMIT",
                        "NOT_DISPATCHED",
                    }
                    # As in the normal path, the baseline may be UNKNOWN because
                    # absence of a dispatch fence is not provable; only the
                    # final terminal Oracle evidence is required for the verdict.
                    authoritative = (
                        final.get("confidence") in {"HIGH", "MEDIUM"}
                        and final.get("outcome") in terminal
                        and final.get("link_method") in {"EXPLICIT", "CONTRACT"}
                    )
                    if not authoritative:
                        verdict = "UNKNOWN"
                    elif (
                        delta_effects == expected_effect_count
                        and delta_amount
                        == int(initial_state["amount_minor"]) * expected_effect_count
                    ):
                        verdict = "PASS"
                    else:
                        verdict = "FAIL"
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
                        "run_result": verdict,
                        "reason": "proxy_fault",
                        "fault_id": str(proxy_fault.get("id")),
                        "fault_type": fault_type,
                        "error": type(exc).__name__,
                    },
                )
                store.finalize_run(run_id, state="COMPLETED", result=verdict)
                return {
                    "run_id": run_id,
                    "logical_action_id": action_id,
                    "result": verdict,
                    "error": type(exc).__name__,
                    "final": final,
                    "attempts": attempt_records,
                }
            try:
                final = oracle.snapshot(
                    case_id,
                    run_id=run_id,
                    order_id=initial_state["order_id"],
                )
            except Exception:  # noqa: BLE001 - keep transport failure evidence-free, not fatal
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
            store.finalize_run(
                run_id,
                state="ERROR",
                result="UNKNOWN",
                error_code="WORKER_TRANSPORT_ERROR",
            )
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

    if used_close_result is not None and not used_close_result["client_sse_closed"]:
        # The declared test-driver close never executed. Keep the observed
        # Oracle state as evidence, but never derive PASS/FAIL from a run whose
        # fault was not injected as declared.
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
                "reason": "close_client_sse_not_executed",
                "trigger_observed": used_close_result["trigger_observed"],
                "close_missed": used_close_result["close_missed"],
                "effect_count": final["effect_count"],
            },
        )
        store.finalize_run(
            run_id, state="ERROR", result="UNKNOWN", error_code="SSE_CLOSE_NOT_EXECUTED"
        )
        return {
            "run_id": run_id,
            "logical_action_id": action_id,
            "result": "UNKNOWN",
            "error": "close_client_sse_not_executed",
            "final": final,
            "attempts": attempt_records,
        }

    if used_drop_fault is not None:
        observed_final = oracle.snapshot(
            case_id,
            run_id=run_id,
            order_id=initial_state["order_id"],
        )
        if (
            observation_window.enabled
            and 0 in observation_window.checkpoints_ms
            and observation_window.final_deadline_ms >= 0
        ):
            store.record_snapshot(
                run_id,
                logical_action_id=action_id,
                checkpoint="observation.checkpoint.0ms",
                snapshot=observed_final,
            )
        final = _drop_before_forward_snapshot(
            observed_final,
            fault=used_drop_fault,
        )
        store.record_snapshot(
            run_id,
            logical_action_id=action_id,
            checkpoint="final",
            snapshot=final,
        )
    else:
        final = await _observe_final_snapshot(
            store,
            oracle,
            run_id=run_id,
            logical_action_id=action_id,
            case_id=case_id,
            order_id=initial_state["order_id"],
            observation=observation_window,
            faults=fault_plan_obj.for_attempt(1),
            protocol_revision=protocol_revision,
        )
    effect_id = final["effects"][0]["effect_id"] if final["effects"] else None
    if store.cancel_requested(run_id):
        # A cancel may arrive while the observation window is polling. The
        # provider job can be cancelled and look terminal to the Oracle before
        # the worker's next pre-call check; an explicit cancel still wins over
        # a PASS/FAIL verdict.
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
    if crash_after_backend_success and final["effect_count"] > 0:
        crash_spec = dict(attempt_records[0])
        crash_spec["attempt_no"] = 1
        _fire_behaviour_faults(
            store,
            run_id=run_id,
            logical_action_id=action_id,
            spec=crash_spec,
            faults=compiled_faults.worker_items,
            protocol_revision=protocol_revision,
            trigger_observed=True,
            extra_attributes={"backend_success_observed": True},
        )
        crash_provider_observed = _store_event_exists(
            store,
            run_id,
            {"provider.effect.committed"},
            source_component="payment_simulator",
        )
        if not crash_provider_observed and component_evidence is not None:
            crash_provider_observed = await _wait_for_producer_events(
                store,
                run_id,
                {"provider.effect.committed"},
                source_component="payment_simulator",
            )
        if not crash_provider_observed:
            if component_evidence is None:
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
                        "provenance": "oracle_derived",
                        "producer_evidence": False,
                    },
                )
            else:
                # Producer evidence is authoritative. If the outbox has not
                # delivered yet, record its absence instead of fabricating a
                # provider event that the outbox may later duplicate.
                _append_producer_missing(
                    store,
                    run_id=run_id,
                    logical_action_id=action_id,
                    spec=attempt_records[0],
                    expected_event_types={"provider.effect.committed"},
                    component="payment_simulator",
                    protocol_revision=protocol_revision,
                )
        store.append_event(
            run_id,
            event_type="custom.worker.crash_after_backend_success",
            source_component="orchestrator",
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
        store.finalize_run(
            run_id,
            state="ERROR",
            result="UNKNOWN",
            error_code="CRASH_AFTER_BACKEND_SUCCESS",
        )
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
    if crash_after_backend_success and final["effect_count"] == 0:
        crash_spec = dict(attempt_records[0])
        crash_spec["attempt_no"] = 1
        for item in compiled_faults.worker_items:
            if item.type in BEHAVIOUR_FAULT_TYPES:
                _append_trigger_unmatched(
                    store,
                    run_id=run_id,
                    logical_action_id=action_id,
                    spec=crash_spec,
                    fault=item.raw,
                    protocol_revision=protocol_revision,
                    observed_status="NO_EFFECT",
                    reason="backend success was not observed",
                )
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
        final.get("confidence") in {"HIGH", "MEDIUM"}
        and final.get("outcome") in terminal_outcomes
        and final.get("link_method") in {"EXPLICIT", "CONTRACT"}
    )
    # A stream close is only a client action. The server's cancellation
    # observation must also determine an outcome: a failed or timed-out
    # provider cancel carries null status/post_commit and cannot support a
    # PASS/FAIL claim.
    if (
        used_close_result is not None
        and used_close_result["client_sse_closed"]
        and (component_evidence is None or not used_close_result["cancel_evidence_valid"])
    ):
        authoritative = False
        store.append_event(
            run_id,
            event_type="custom.cancellation.evidence_missing",
            source_component="orchestrator",
            attempt_origin="UNKNOWN",
            link_method="UNKNOWN",
            confidence="UNKNOWN",
            logical_action_id=action_id,
            protocol_revision=protocol_revision,
            attributes={
                "server_cancellation_observed": used_close_result["cancel_observed"],
                "cancel_evidence_valid": used_close_result["cancel_evidence_valid"],
                "provider_cancel_status": used_close_result["provider_cancel_status"],
                "post_commit": used_close_result["post_commit"],
                "component_evidence": component_evidence is not None,
                "provider_terminal_observed": used_close_result["provider_terminal_observed"],
                "verdict_effect": "UNKNOWN",
            },
        )
    actual_attempt_count = len(attempt_records)
    provider_attributes: dict[str, Any] = {
        "effect_count": delta_effects,
        "total_amount_minor": delta_amount,
        "baseline_effect_count": baseline_effects,
        "provenance": "oracle_derived",
    }
    if attempts > 1:
        provider_attributes["attempt_count"] = actual_attempt_count
        provider_attributes["planned_attempt_count"] = attempts
        provider_attributes["expected_effect_count"] = expected_effect_count
        provider_attributes["duplicate_effect_count"] = max(0, delta_effects)
        provider_attributes["concurrent"] = concurrent
    provider_final_types = {
        "provider.effect.committed",
        "provider.effect.rejected",
        "provider.job.cancelled_before_commit",
    }
    observed_provider_final = _store_event_exists(
        store,
        run_id,
        provider_final_types,
        source_component="payment_simulator",
    )
    if authoritative and not observed_provider_final and component_evidence is not None:
        observed_provider_final = await _wait_for_producer_events(
            store,
            run_id,
            provider_final_types,
            source_component="payment_simulator",
        )
    if authoritative and not observed_provider_final:
        if component_evidence is None:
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
                attributes={**provider_attributes, "producer_evidence": False},
            )
        else:
            _append_producer_missing(
                store,
                run_id=run_id,
                logical_action_id=action_id,
                spec=attempt_records[0] if attempt_records else None,
                expected_event_types=provider_final_types,
                component="payment_simulator",
                protocol_revision=protocol_revision,
            )
    elif not authoritative and component_evidence is None:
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
        finalized_attributes["attempt_count"] = actual_attempt_count
        finalized_attributes["planned_attempt_count"] = attempts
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
