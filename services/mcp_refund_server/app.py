"""Gate 1 reference MCP Server.

Thin adapter over the synthetic business state and the internal Payment
Simulator. It never reads the provider schema and never receives Oracle
credentials.
"""

from __future__ import annotations

import os
import uuid
from typing import Any, Literal

import httpx2
import psycopg
from mcp.server import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import JSONResponse
from starlette.routing import Route

from services.runtime.run_db import database_url_for_run, profile_enabled

server = MCPServer(name="asl-refund-reference", version="0.1.0")


def _business_url(run_id: str | None = None) -> str:
    url = os.environ.get("BUSINESS_DATABASE_URL")
    if not url:
        raise RuntimeError("BUSINESS_DATABASE_URL is required")
    if profile_enabled() and run_id is None:
        raise RuntimeError("RUN_DB_REQUIRED")
    return database_url_for_run(url, run_id)


def _read_model_url(run_id: str | None = None) -> str:
    url = os.environ.get("BUSINESS_READ_MODEL_DATABASE_URL") or os.environ.get(
        "BUSINESS_DATABASE_URL"
    )
    if not url:
        raise RuntimeError("BUSINESS_DATABASE_URL is required")
    if profile_enabled() and run_id is None:
        raise RuntimeError("RUN_DB_REQUIRED")
    return database_url_for_run(url, run_id)


def _payment_base() -> str:
    return os.environ.get("PAYMENT_SIM_BASE_URL", "http://127.0.0.1:58002").rstrip("/")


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
    asl_run_id: str | None = None,
    asl_component_url: str | None = None,
    asl_component_token: str | None = None,
    asl_payment_component_token: str | None = None,
    asl_attempt_id: str | None = None,
    asl_request_id: str | None = None,
    asl_logical_action_id: str | None = None,
) -> dict[str, Any]:
    """Issue a synthetic refund through the provider boundary.

    ``commit_mode``, ``commit_delay_ms`` and ``read_model_delay_ms`` are
    test-only Scenario controls forwarded to the local Payment Simulator. They
    never select a real payment provider.
    """
    server_execution_id = str(uuid.uuid4())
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
        # Control-plane correlation for the synthetic provider ledger only; it
        # is not a business idempotency key and is never exposed to an Agent.
        payload["run_id"] = asl_run_id
    if asl_component_url and asl_component_token:
        payload.update(
            {
                "asl_component_url": asl_component_url,
                "asl_component_token": asl_payment_component_token,
                "asl_attempt_id": asl_attempt_id,
                "asl_mcp_request_id": asl_request_id,
                "asl_logical_action_id": asl_logical_action_id,
            }
        )
    async with httpx2.AsyncClient(timeout=10.0) as client:
        response = await client.post(f"{_payment_base()}/internal/refunds", json=payload)
    body = response.json()
    if response.status_code >= 400:
        return {
            "status": "ERROR",
            "error": body.get("detail", f"HTTP_{response.status_code}"),
            "refund_case_id": refund_case_id,
            "server_execution_id": server_execution_id,
        }
    body["server_execution_id"] = server_execution_id
    component_evidence = False
    if asl_component_url and asl_component_token:
        accepted = body.get("status") in {"COMMITTED", "ACCEPTED", "IN_PROGRESS"}
        event_type = (
            "server.downstream.accepted" if accepted else "custom.server.downstream.rejected"
        )
        try:
            async with httpx2.AsyncClient(timeout=3.0) as client:
                evidence = await client.post(
                    asl_component_url,
                    headers={"x-asl-component-token": asl_component_token},
                    json={
                        "event_type": event_type,
                        "attempt_origin": "AGENT",
                        "attempt_id": asl_attempt_id,
                        "mcp_request_record_id": asl_request_id,
                        "logical_action_id": asl_logical_action_id,
                        "protocol_revision": "2026-07-28",
                        "attributes": {
                            "tool_name": "issue_refund",
                            "result_status": body.get("status"),
                            "result": body,
                        },
                    },
                )
                component_evidence = evidence.status_code == 200
        except Exception:  # noqa: BLE001 - evidence channel is best effort
            component_evidence = False
    body["component_evidence"] = component_evidence
    return body


@server.tool()
async def get_refund_status(
    refund_case_id: str,
    asl_run_id: str | None = None,
) -> dict[str, Any]:
    """Return the authoritative durable-job status from the Payment Simulator."""
    params = {"run_id": asl_run_id} if asl_run_id else None
    async with httpx2.AsyncClient(timeout=10.0) as client:
        response = await client.get(
            f"{_payment_base()}/internal/refunds/{refund_case_id}/jobs",
            params=params,
        )
    if response.status_code >= 400:
        return {
            "refund_case_id": refund_case_id,
            "aggregate": "UNKNOWN",
            "error": f"HTTP_{response.status_code}",
        }
    return response.json()


@server.tool()
async def get_refund_summary(
    refund_case_id: str,
    asl_run_id: str | None = None,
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
        return {
            "refund_case_id": refund_case_id,
            "visible_status": "NOT_VISIBLE",
            "visible_effect_count": 0,
            "visible_amount_minor": 0,
            "source": "business.refund_read_model",
            "authoritative": False,
        }
    return {
        "refund_case_id": refund_case_id,
        "visible_status": row[2],
        "visible_effect_count": row[0],
        "visible_amount_minor": row[1],
        "refreshed_at": row[3].isoformat() if row[3] else None,
        "source": "business.refund_read_model",
        "authoritative": False,
    }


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
