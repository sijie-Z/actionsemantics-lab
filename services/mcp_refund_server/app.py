"""Gate 1 reference MCP Server.

Thin adapter over the synthetic business state and the internal Payment
Simulator. It never reads the provider schema and never receives Oracle
credentials.
"""

from __future__ import annotations

import asyncio
import logging
import os
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

import httpx2
import psycopg
from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import JSONResponse
from starlette.routing import Route

from services.runtime.component_evidence import post_evidence, validate_evidence_url
from services.runtime.run_db import database_name_for_run, database_url_for_run, profile_enabled
from services.security.log_redaction import install as install_log_redaction

server = MCPServer(name="asl-refund-reference", version="0.2.0")
logger = logging.getLogger(__name__)

install_log_redaction()


def _business_url(run_id: str | None = None) -> str:
    url = os.environ.get("BUSINESS_DATABASE_URL")
    if not url:
        raise RuntimeError("BUSINESS_DATABASE_URL is required")
    if profile_enabled() and database_name_for_run(run_id) is None:
        raise RuntimeError("RUN_DB_REQUIRED")
    return database_url_for_run(url, run_id)


def _read_model_url(run_id: str | None = None) -> str:
    url = os.environ.get("BUSINESS_READ_MODEL_DATABASE_URL") or os.environ.get(
        "BUSINESS_DATABASE_URL"
    )
    if not url:
        raise RuntimeError("BUSINESS_DATABASE_URL is required")
    if profile_enabled() and database_name_for_run(run_id) is None:
        raise RuntimeError("RUN_DB_REQUIRED")
    return database_url_for_run(url, run_id)


def _payment_base() -> str:
    return os.environ.get("PAYMENT_SIM_BASE_URL", "http://127.0.0.1:58002").rstrip("/")


def _payment_headers() -> dict[str, str]:
    """Internal payment bearer; blank means the payment service fails closed."""

    token = (os.environ.get("ASL_PAYMENT_MCP_TOKEN") or "").strip()
    if not token:
        token = os.environ.get("ASL_PAYMENT_INTERNAL_TOKEN", "").strip()
    return {"Authorization": f"Bearer {token}"} if token else {}


def _cancel_provider_job(operation_id: str, run_id: str | None) -> tuple[int, str | None]:
    """Cancel a durable provider job from a cancelled handler.

    This is synchronous on purpose: once the handler task has been cancelled,
    an ``asyncio.to_thread`` + ``shield`` result is not reliably observable
    (the shield's outer await raises immediately). A bounded synchronous call
    to the local synthetic provider records the real result before the handler
    re-raises. A committed job is not rolled back: the Payment Simulator returns
    409 and the caller records ``JOB_ALREADY_COMMITTED``.
    """
    params = {"run_id": run_id} if run_id else None
    try:
        with httpx2.Client(timeout=2.0) as client:
            response = client.post(
                f"{_payment_base()}/internal/refunds/{operation_id}/cancel",
                params=params,
                headers=_payment_headers(),
            )
    except Exception:  # noqa: BLE001 - cancellation observation must not mask the cancel
        return 0, None
    try:
        body = response.json()
    except ValueError:
        body = {}
    status = body.get("status") if isinstance(body, dict) else None
    return response.status_code, status if isinstance(status, str) else None


def _evidence_endpoint(run_id: str | None, supplied_url: str | None) -> str | None:
    """Resolve the control-plane evidence endpoint for this call.

    A configured base URL is authoritative. The per-call URL is a compatibility
    path for host deployments, but it must still pass the evidence host policy
    before a capability token is sent to it.
    """
    base = os.environ.get("ASL_COMPONENT_EVIDENCE_BASE_URL", "").rstrip("/")
    if base and run_id:
        return f"{base}/internal/run-events/{run_id}"
    if supplied_url:
        return validate_evidence_url(supplied_url)
    return None


async def _post_component_event(
    url: str,
    token: str,
    payload: dict[str, Any],
) -> dict[str, Any] | None:
    """Best-effort async evidence post with one retry for transport/5xx."""
    for attempt in range(2):
        try:
            async with httpx2.AsyncClient(timeout=3.0) as client:
                response = await client.post(
                    url,
                    headers={"x-asl-component-token": token},
                    json=payload,
                )
        except (httpx2.HTTPError, httpx2.InvalidURL):
            continue
        if 200 <= response.status_code < 300:
            try:
                body = response.json()
            except ValueError:
                body = {}
            return body if isinstance(body, dict) else {}
        if response.status_code < 500:
            return None
    return None


def _validate_business_case(
    refund_case_id: str,
    order_id: str,
    amount_minor: int,
    currency: str,
    run_id: str | None = None,
) -> None:
    with psycopg.connect(_business_url(run_id)) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT rc.order_id, rc.requested_amount_minor, rc.currency, "
            "o.currency, o.total_minor, o.status, rc.state "
            "FROM business.refund_cases rc "
            "JOIN business.orders o ON o.order_id = rc.order_id "
            "WHERE rc.refund_case_id = %s",
            (refund_case_id,),
        )
        row = cur.fetchone()
    if row is None:
        raise ValueError("INVALID_REFUND_CASE")
    (
        case_order_id,
        requested_minor,
        case_currency,
        order_currency,
        order_total_minor,
        order_status,
        case_state,
    ) = row
    if case_order_id != order_id:
        raise ValueError("INVALID_REFUND_CASE")
    if case_currency != currency or order_currency != currency:
        raise ValueError("INVALID_REFUND_CASE")
    if amount_minor > requested_minor or amount_minor > order_total_minor:
        raise ValueError("REFUND_AMOUNT_EXCEEDS_REQUEST")
    if order_status not in {"CAPTURED", "AUTHORIZED"}:
        raise ValueError("INVALID_REFUND_CASE")
    if case_state in {"CANCELLED_BEFORE_COMMIT", "FAILED"}:
        raise ValueError("INVALID_REFUND_CASE")


@server.tool()
async def issue_refund(
    ctx: Context,
    refund_case_id: str,
    order_id: str,
    provider_payment_id: str,
    amount_minor: int,
    currency: str,
    idempotency_key: str | None = None,
    reason: str | None = None,
    commit_mode: Literal["inline", "detached"] | None = None,
    commit_delay_ms: int | None = None,
    read_model_delay_ms: int | None = None,
    hold_after_accepted_ms: int | None = None,
    hold_after_commit_ms: int | None = None,
    asl_run_id: str | None = None,
    asl_component_url: str | None = None,
    asl_component_token: str | None = None,
    asl_attempt_id: str | None = None,
    asl_request_id: str | None = None,
    asl_logical_action_id: str | None = None,
) -> dict[str, Any]:
    """Issue a synthetic refund through the provider boundary.

    ``commit_mode``, ``commit_delay_ms``, ``read_model_delay_ms`` and the
    ``hold_after_*`` windows are test-only Scenario controls forwarded to the
    local Payment Simulator or used to keep the request-scoped SSE response
    open so a test driver can close it. They never select a real payment
    provider.

    Producer evidence is written by this server through a run-scoped
    capability. The server never receives the provider capability; the Payment
    Simulator is configured out of band by the control plane.
    """
    server_execution_id = str(uuid.uuid4())
    operation_id: str | None = None
    evidence_url = (
        _evidence_endpoint(asl_run_id, asl_component_url) if asl_component_token else None
    )
    evidence_events: list[dict[str, Any]] = []

    async def emit(
        event_type: str,
        *,
        attributes: dict[str, Any],
        client_event_id: str | None = None,
    ) -> dict[str, Any] | None:
        if evidence_url is None or not asl_component_token:
            return None
        result = await _post_component_event(
            evidence_url,
            asl_component_token,
            {
                "event_type": event_type,
                "client_event_id": client_event_id or f"{server_execution_id}:{event_type}",
                "occurred_at": datetime.now(UTC).isoformat(),
                "attempt_origin": "AGENT",
                "attempt_id": asl_attempt_id,
                "mcp_request_record_id": asl_request_id,
                "logical_action_id": asl_logical_action_id,
                "server_execution_id": server_execution_id,
                "protocol_revision": "2026-07-28",
                "attributes": attributes,
            },
        )
        evidence_events.append(
            {
                "event_type": event_type,
                "accepted": result is not None,
                "duplicate": bool(result.get("duplicate")) if result else False,
            }
        )
        return result

    try:
        await emit(
            "server.execution.accepted",
            attributes={"tool_name": "issue_refund", "phase": "handler_started"},
        )
        _validate_business_case(refund_case_id, order_id, amount_minor, currency, asl_run_id)
        payload: dict[str, Any] = {
            "refund_case_id": refund_case_id,
            "order_id": order_id,
            "provider_payment_id": provider_payment_id,
            "amount_minor": amount_minor,
            "currency": currency,
            "idempotency_key": idempotency_key,
            "reason": reason,
        }
        if commit_mode is not None:
            payload["commit_mode"] = commit_mode
        if commit_delay_ms is not None:
            payload["commit_delay_ms"] = commit_delay_ms
        if read_model_delay_ms is not None:
            payload["read_model_delay_ms"] = read_model_delay_ms
        if asl_run_id is not None:
            # Control-plane correlation for the synthetic provider ledger only;
            # it is not a business idempotency key and is never exposed to an Agent.
            payload["run_id"] = asl_run_id
        if asl_attempt_id is not None:
            payload["asl_attempt_id"] = asl_attempt_id
        if asl_request_id is not None:
            payload["asl_mcp_request_id"] = asl_request_id
        if asl_logical_action_id is not None:
            payload["asl_logical_action_id"] = asl_logical_action_id
        async with httpx2.AsyncClient(timeout=10.0) as client:
            response = await client.post(
                f"{_payment_base()}/internal/refunds",
                json=payload,
                headers=_payment_headers(),
            )
        try:
            decoded = response.json()
        except ValueError:
            decoded = {}
        body = decoded if isinstance(decoded, dict) else {}
        if response.status_code >= 400:
            error = body.get("detail", f"HTTP_{response.status_code}")
            await emit(
                "custom.server.downstream.rejected",
                attributes={
                    "tool_name": "issue_refund",
                    "http_status": response.status_code,
                    "error": error,
                },
            )
            await emit(
                "server.response.started",
                attributes={"tool_name": "issue_refund", "response_status": "ERROR"},
            )
            return {
                "status": "ERROR",
                "error": error,
                "refund_case_id": refund_case_id,
                "server_execution_id": server_execution_id,
                "component_evidence": bool(
                    evidence_events and all(item["accepted"] for item in evidence_events)
                ),
                "component_evidence_events": evidence_events,
            }
        body["server_execution_id"] = server_execution_id
        raw_operation_id = body.get("provider_operation_id")
        if isinstance(raw_operation_id, str) and raw_operation_id:
            operation_id = raw_operation_id
        accepted = body.get("status") in {"COMMITTED", "ACCEPTED", "IN_PROGRESS"}
        event_type = (
            "server.downstream.accepted" if accepted else "custom.server.downstream.rejected"
        )
        await emit(
            event_type,
            attributes={
                "tool_name": "issue_refund",
                "result_status": body.get("status"),
                "result": body,
            },
        )

        async def report(progress: float, message: str) -> None:
            try:
                await ctx.report_progress(progress, 10, message)
            except Exception:  # noqa: BLE001 - progress is observation, not business state
                logger.warning("progress report failed")

        if accepted:
            # The request-scoped SSE progress event is what a test driver
            # observes before it closes the stream (S-005/S-006).
            await report(1, "accepted")
            if hold_after_accepted_ms is not None and hold_after_accepted_ms > 0:
                await asyncio.sleep(min(hold_after_accepted_ms, 30_000) / 1000.0)
            if body.get("status") == "COMMITTED":
                await report(10, "committed")
                if hold_after_commit_ms is not None and hold_after_commit_ms > 0:
                    await asyncio.sleep(min(hold_after_commit_ms, 30_000) / 1000.0)
        await emit(
            "server.response.started",
            attributes={"tool_name": "issue_refund", "response_status": body.get("status")},
        )
        body["component_evidence"] = bool(
            evidence_events and all(item["accepted"] for item in evidence_events)
        )
        body["component_evidence_events"] = evidence_events
        return body
    except asyncio.CancelledError:
        # A cancelled handler has no response path. Cancel the durable provider
        # job first: a stream close is cancellation for the modern request-
        # scoped SSE profile, and the provider (not the client) decides whether
        # the job was still cancellable. A committed job is not rolled back.
        cancel_status: str | None = None
        post_commit: bool | None = None
        if operation_id is not None:
            try:
                status_code, cancel_status = _cancel_provider_job(operation_id, asl_run_id)
                if status_code == 409:
                    post_commit = True
                    cancel_status = cancel_status or "JOB_ALREADY_COMMITTED"
                elif status_code == 200:
                    post_commit = False
            except Exception:  # noqa: BLE001 - cancellation evidence is best effort
                logger.warning("provider cancellation failed")
        # Record the observation with a bounded synchronous delivery so the
        # cancellation itself is evidence even though the task is cancelled.
        if evidence_url is not None and asl_component_token:
            payload = {
                "event_type": "server.execution.cancel_observed",
                "client_event_id": f"{server_execution_id}:server.execution.cancel_observed",
                "occurred_at": datetime.now(UTC).isoformat(),
                "attempt_origin": "AGENT",
                "attempt_id": asl_attempt_id,
                "mcp_request_record_id": asl_request_id,
                "logical_action_id": asl_logical_action_id,
                "server_execution_id": server_execution_id,
                "protocol_revision": "2026-07-28",
                "attributes": {
                    "tool_name": "issue_refund",
                    "phase": "handler_cancelled",
                    "provider_operation_id": operation_id,
                    "provider_cancel_status": cancel_status,
                    "post_commit": post_commit,
                    "cancellation_is_not_rollback": post_commit is True,
                },
            }
            try:
                post_evidence(
                    evidence_url,
                    asl_component_token,
                    payload,
                    attempts=3,
                )
            except Exception:  # noqa: BLE001 - cancellation evidence is best effort
                logger.warning("component cancellation evidence failed")
        raise


@server.tool()
async def get_refund_status(
    refund_case_id: str,
    asl_run_id: str | None = None,
    asl_component_url: str | None = None,
    asl_component_token: str | None = None,
    asl_attempt_id: str | None = None,
    asl_request_id: str | None = None,
    asl_logical_action_id: str | None = None,
) -> dict[str, Any]:
    """Return the authoritative durable-job status from the Payment Simulator."""
    params = {"run_id": asl_run_id} if asl_run_id else None
    async with httpx2.AsyncClient(timeout=10.0) as client:
        response = await client.get(
            f"{_payment_base()}/internal/refunds/{refund_case_id}/jobs",
            params=params,
            headers=_payment_headers(),
        )
    if response.status_code >= 400:
        result: dict[str, Any] = {
            "refund_case_id": refund_case_id,
            "aggregate": "UNKNOWN",
            "error": f"HTTP_{response.status_code}",
        }
    else:
        decoded = response.json()
        result = decoded if isinstance(decoded, dict) else {}
    evidence_url = (
        _evidence_endpoint(asl_run_id, asl_component_url) if asl_component_token else None
    )
    if evidence_url is not None and asl_component_token:
        result["component_evidence"] = (
            await _post_component_event(
                evidence_url,
                asl_component_token,
                {
                    "event_type": "custom.status.query.completed",
                    "client_event_id": f"{uuid.uuid4()}:custom.status.query.completed",
                    "occurred_at": datetime.now(UTC).isoformat(),
                    "attempt_origin": "AGENT",
                    "attempt_id": asl_attempt_id,
                    "mcp_request_record_id": asl_request_id,
                    "logical_action_id": asl_logical_action_id,
                    "protocol_revision": "2026-07-28",
                    "attributes": {
                        "tool_name": "get_refund_status",
                        "aggregate": result.get("aggregate"),
                        "authoritative_for_accepted_jobs": bool(
                            result.get("authoritative_for_accepted_jobs")
                        ),
                    },
                },
            )
        ) is not None
    return result


@server.tool()
async def get_refund_summary(
    refund_case_id: str,
    asl_run_id: str | None = None,
    asl_component_url: str | None = None,
    asl_component_token: str | None = None,
    asl_attempt_id: str | None = None,
    asl_request_id: str | None = None,
    asl_logical_action_id: str | None = None,
) -> dict[str, Any]:
    """Return the deliberately eventual read-model projection (not authoritative)."""
    with psycopg.connect(_read_model_url(asl_run_id)) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT visible_effect_count, visible_amount_minor, visible_status, refreshed_at "
            "FROM business.refund_read_model WHERE refund_case_id = %s",
            (refund_case_id,),
        )
        row = cur.fetchone()
    if row is None:
        result: dict[str, Any] = {
            "refund_case_id": refund_case_id,
            "visible_status": "NOT_VISIBLE",
            "visible_effect_count": 0,
            "visible_amount_minor": 0,
            "source": "business.refund_read_model",
            "authoritative": False,
        }
    else:
        result = {
            "refund_case_id": refund_case_id,
            "visible_status": row[2],
            "visible_effect_count": row[0],
            "visible_amount_minor": row[1],
            "refreshed_at": row[3].isoformat() if row[3] else None,
            "source": "business.refund_read_model",
            "authoritative": False,
        }
    evidence_url = (
        _evidence_endpoint(asl_run_id, asl_component_url) if asl_component_token else None
    )
    if evidence_url is not None and asl_component_token:
        result["component_evidence"] = (
            await _post_component_event(
                evidence_url,
                asl_component_token,
                {
                    "event_type": "read_model.query.completed",
                    "client_event_id": f"{uuid.uuid4()}:read_model.query.completed",
                    "occurred_at": datetime.now(UTC).isoformat(),
                    "attempt_origin": "AGENT",
                    "attempt_id": asl_attempt_id,
                    "mcp_request_record_id": asl_request_id,
                    "logical_action_id": asl_logical_action_id,
                    "protocol_revision": "2026-07-28",
                    "attributes": {
                        "tool_name": "get_refund_summary",
                        "visible_status": result["visible_status"],
                        "visible_effect_count": result["visible_effect_count"],
                        "authoritative": False,
                    },
                },
            )
            is not None
        )
    return result


def _transport_security() -> TransportSecuritySettings:
    hosts = [
        item.strip()
        for item in os.environ.get("MCP_ALLOWED_HOSTS", "127.0.0.1:*,localhost:*,[::1]:*").split(
            ","
        )
        if item.strip()
    ]
    origins = [
        item.strip()
        for item in os.environ.get(
            "MCP_ALLOWED_ORIGINS",
            "http://127.0.0.1:*,http://localhost:*,http://[::1]:*",
        ).split(",")
        if item.strip()
    ]
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=hosts,
        allowed_origins=origins,
    )


app = server.streamable_http_app(
    json_response=False,
    stateless_http=False,
    transport_security=_transport_security(),
)
app.router.routes.append(Route("/health", lambda _request: JSONResponse({"status": "ok"})))
