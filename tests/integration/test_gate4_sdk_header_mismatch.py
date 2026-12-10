"""Gate 4: real SDK v2.3.0 HeaderMismatch re-list/retry with zero first effect.

The pinned SDK rejects a ``tools/call`` sent before the tool listing exists,
re-lists tools, and resends exactly once. This test drives that real wire
sequence against an annotated tool that performs a real Payment Simulator
write, records the second attempt as ``CLIENT_SDK`` with a parent link, and
reads the Oracle back to prove the rejected call produced no business effect.

The re-list/retry happens inside the client library, after the HTTP response
leaves the server and outside the proxy's view. The test driver therefore
records what it observed on the wire as the ``CLIENT_SDK`` attempt; the
product's fault compiler deliberately rejects ``sdk_header_mismatch_retry`` as
a product-path fault (see ``docs/03_architecture/fault_capability_matrix.md``).
The persisted row still uses the normal attempt/event API, so the workbench can
model and report this client-side retry once an observer records it.
"""

from __future__ import annotations

import asyncio
import json
import os
from typing import Annotated, Any, cast

import httpx2
import psycopg
import pytest
from mcp.client import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp_types import RequestParamsMeta
from pydantic import Field

from services.oracle.reader import OracleReader
from services.runtime.mcp_identity import identity_from_meta, identity_meta
from services.worker.store import RunStore
from tests.protocol.uvicorn_runner import start_asgi_app, stop_asgi_app

pytestmark = pytest.mark.integration

HOST = os.environ.get("ASL_PG_HOST", "127.0.0.1")
PORT = os.environ.get("ASL_PG_PORT", "55432")
CONTROL_URL = os.environ.get(
    "DATABASE_URL",
    f"postgresql+psycopg://asl_control_login:local-control-only-change-me@{HOST}:{PORT}/actionsemantics",
).replace("postgresql+psycopg://", "postgresql://")

REFUND_CASE = "CASE-G1-001"
ORDER_ID = "ORDER-G1-001"
PAYMENT_ID = "PAY-G1-001"
CURRENCY_HEADER = "X-Currency"


def _build_server(
    *,
    payment_url: str,
    invocations: list[dict[str, Any]],
) -> MCPServer:
    server = MCPServer(name="asl-gate4-sdk-fixture", version="0.0.0")

    @server.tool()
    async def annotated_refund(
        ctx: Context,
        refund_case_id: str,
        order_id: str,
        provider_payment_id: str,
        amount_minor: int,
        currency: Annotated[str, Field(json_schema_extra={"x-mcp-header": CURRENCY_HEADER})],
        idempotency_key: str,
    ) -> dict[str, Any]:
        """Perform one real synthetic refund through the Payment Simulator."""
        identity = identity_from_meta(ctx.request_context.meta)
        invocations.append({"tool": "annotated_refund", "currency": currency})
        payload: dict[str, Any] = {
            "refund_case_id": refund_case_id,
            "order_id": order_id,
            "provider_payment_id": provider_payment_id,
            "amount_minor": amount_minor,
            "currency": currency,
            "idempotency_key": idempotency_key,
        }
        if identity["run_id"] is not None:
            payload["run_id"] = identity["run_id"]
        if identity["logical_action_id"] is not None:
            payload["asl_logical_action_id"] = identity["logical_action_id"]
        headers = {}
        token = os.environ.get("ASL_PAYMENT_INTERNAL_TOKEN", "").strip()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        async with httpx2.AsyncClient(timeout=10.0) as client:
            response = await client.post(
                f"{payment_url.rstrip('/')}/internal/refunds",
                json=payload,
                headers=headers,
            )
        response.raise_for_status()
        return response.json()

    return server


def _json_body(request: httpx2.Request) -> dict[str, Any]:
    try:
        value = json.loads(request.content)
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def test_sdk_header_mismatch_retry_tagged_client_sdk(
    gate1_services: dict[str, Any],
) -> None:
    store = RunStore(CONTROL_URL)
    ids = store.create_fixture_run()
    run_id = ids["run_id"]
    store.start_run(run_id)
    action_id = store.create_logical_action(
        run_id, business_identity={"refund_case_id": REFUND_CASE}
    )
    first_attempt = store.create_attempt(action_id, attempt_no=1, attempt_origin="AGENT")

    invocations: list[dict[str, Any]] = []
    wire: list[dict[str, Any]] = []
    observed: dict[str, Any] = {}
    retry_attempt: dict[str, str] = {}

    async def exercise() -> None:
        server = _build_server(
            payment_url=gate1_services["payment_url"],
            invocations=invocations,
        )
        running = start_asgi_app(
            server.streamable_http_app(json_response=False, stateless_http=False)
        )

        async def on_response(response: httpx2.Response) -> None:
            body = await response.aread()
            request_body = _json_body(response.request)
            method = request_body.get("method")
            if method not in {"tools/call", "tools/list"}:
                return
            error_code: int | None = None
            try:
                document = json.loads(body)
            except ValueError:
                document = {}
            if isinstance(document, dict) and isinstance(document.get("error"), dict):
                error_code = document["error"].get("code")
            entry = {
                "method": method,
                "status": response.status_code,
                "jsonrpc_id": request_body.get("id"),
                "mcp_param": response.request.headers.get("mcp-param-x-currency"),
                "error_code": error_code,
            }
            wire.append(entry)
            if (
                method == "tools/call"
                and response.status_code == 400
                and error_code == -32020
                and "first_rejection_effect_count" not in observed
            ):
                snapshot = await asyncio.to_thread(
                    lambda: OracleReader().snapshot(REFUND_CASE, run_id=run_id)
                )
                observed["first_rejection_effect_count"] = snapshot["effect_count"]
                observed["first_rejection_handler_invocations"] = len(invocations)
                retry_attempt["attempt_id"] = await asyncio.to_thread(
                    store.create_attempt,
                    action_id,
                    attempt_no=2,
                    attempt_origin="CLIENT_SDK",
                    parent_attempt_id=first_attempt,
                )

        http_client = httpx2.AsyncClient(
            timeout=30.0,
            event_hooks={"response": [on_response]},
        )
        transport = streamable_http_client(f"{running.base_url}/mcp", http_client=http_client)
        try:
            async with Client(transport, mode="auto") as client:
                assert client.protocol_version == "2026-07-28"
                await client.call_tool(
                    "annotated_refund",
                    {
                        "refund_case_id": REFUND_CASE,
                        "order_id": ORDER_ID,
                        "provider_payment_id": PAYMENT_ID,
                        "amount_minor": 5000,
                        "currency": "USD",
                        "idempotency_key": "gate4-sdk-header-mismatch",
                    },
                    meta=cast(
                        RequestParamsMeta,
                        identity_meta(run_id=run_id, logical_action_id=action_id),
                    ),
                )
        finally:
            await http_client.aclose()
            stop_asgi_app(running)

    asyncio.run(exercise())

    tools_calls = [entry for entry in wire if entry["method"] == "tools/call"]
    assert [entry["status"] for entry in tools_calls] == [400, 200]
    assert tools_calls[0]["error_code"] == -32020
    assert tools_calls[0]["mcp_param"] is None
    assert tools_calls[1]["mcp_param"] == "USD"
    assert [entry["method"] for entry in wire] == [
        "tools/call",
        "tools/list",
        "tools/call",
    ]
    assert tools_calls[1]["jsonrpc_id"] is not None
    assert tools_calls[0]["jsonrpc_id"] != tools_calls[1]["jsonrpc_id"]
    assert observed["first_rejection_effect_count"] == 0
    assert observed["first_rejection_handler_invocations"] == 0
    assert len(invocations) == 1

    final = asyncio.run(
        asyncio.to_thread(lambda: OracleReader().snapshot(REFUND_CASE, run_id=run_id))
    )
    assert final["outcome"] == "COMMITTED"
    assert final["confidence"] == "HIGH"
    assert final["link_method"] == "CONTRACT"
    assert final["effect_count"] == 1
    effect_id = final["effects"][0]["effect_id"]

    second_attempt = retry_attempt["attempt_id"]
    first_request = store.record_request(
        first_attempt,
        jsonrpc_request_id=tools_calls[0]["jsonrpc_id"],
        method="tools/call",
        tool_name="annotated_refund",
        protocol_profile="mcp-http-2026-07-28",
    )
    second_request = store.record_request(
        second_attempt,
        jsonrpc_request_id=tools_calls[1]["jsonrpc_id"],
        method="tools/call",
        tool_name="annotated_refund",
        protocol_profile="mcp-http-2026-07-28",
    )
    store.record_snapshot(
        run_id,
        logical_action_id=action_id,
        checkpoint="final",
        snapshot=final,
    )
    store.append_event(
        run_id,
        event_type="client_sdk.header_mismatch",
        source_component="client_sdk",
        attempt_origin="CLIENT_SDK",
        link_method="EXPLICIT",
        confidence="HIGH",
        logical_action_id=action_id,
        attempt_id=second_attempt,
        mcp_request_record_id=second_request,
        jsonrpc_request_id=tools_calls[1]["jsonrpc_id"],
        protocol_revision="2026-07-28",
        attributes={
            "parent_attempt_id": first_attempt,
            "retry_count": 1,
            "rejected_jsonrpc_request_id": tools_calls[0]["jsonrpc_id"],
            "rejected_mcp_request_record_id": first_request,
            "rejected_call_effect_count": observed["first_rejection_effect_count"],
            "relist_tool_name": "annotated_refund",
        },
    )
    store.append_event(
        run_id,
        event_type="provider.effect.committed",
        source_component="payment_simulator",
        attempt_origin="CLIENT_SDK",
        link_method="CONTRACT",
        confidence="HIGH",
        logical_action_id=action_id,
        attempt_id=second_attempt,
        mcp_request_record_id=second_request,
        jsonrpc_request_id=tools_calls[1]["jsonrpc_id"],
        effect_id=effect_id,
        protocol_revision="2026-07-28",
        attributes={"amount_minor": 5000, "currency": "USD"},
    )
    store.finalize_run(run_id, state="COMPLETED", result="PASS")

    with psycopg.connect(CONTROL_URL, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT attempt_no, attempt_origin, parent_attempt_id::text "
            "FROM control.attempts WHERE logical_action_id = %s ORDER BY attempt_no",
            (action_id,),
        )
        attempts = cur.fetchall()
        assert [row[0] for row in attempts] == [1, 2]
        assert [row[1] for row in attempts] == ["AGENT", "CLIENT_SDK"]
        assert attempts[0][2] is None
        assert attempts[1][2] == first_attempt

        cur.execute(
            "SELECT id::text, attempt_id::text, jsonrpc_request_id "
            "FROM control.mcp_requests WHERE attempt_id IN (%s, %s)",
            (first_attempt, second_attempt),
        )
        requests = cur.fetchall()
        assert len(requests) == 2
        assert {row[1] for row in requests} == {first_attempt, second_attempt}
        assert len({str(row[2]) for row in requests}) == 2

        cur.execute(
            "SELECT event_type, attempt_origin, attempt_id::text, link_method, "
            "confidence, effect_id::text FROM control.run_events WHERE run_id = %s "
            "ORDER BY sequence_no",
            (run_id,),
        )
        events = cur.fetchall()

    mismatch = [row for row in events if row[0] == "client_sdk.header_mismatch"]
    assert len(mismatch) == 1
    assert mismatch[0][1] == "CLIENT_SDK"
    assert mismatch[0][2] == second_attempt
    assert mismatch[0][3] == "EXPLICIT"
    assert mismatch[0][4] == "HIGH"

    provider = [row for row in events if row[0] == "provider.effect.committed"]
    assert len(provider) == 1
    assert provider[0][2] == second_attempt
    assert provider[0][5] == effect_id

    with psycopg.connect(CONTROL_URL, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT result FROM control.runs WHERE id = %s",
            (run_id,),
        )
        assert cur.fetchone() == ("PASS",)
