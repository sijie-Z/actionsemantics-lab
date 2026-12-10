"""Gate 2 protocol-aware MCP proxy and deterministic transport faults.

The proxy forwards ``POST /mcp`` to one upstream, streams JSON/SSE responses,
validates modern MCP routing headers against the JSON-RPC body, and can apply
one configured transport-level fault. It never rewrites business parameters or
injects idempotency keys.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import time
from collections.abc import AsyncIterator, Callable
from contextvars import ContextVar
from typing import Any

import httpx2
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route

from services.proxy.evidence import (
    RUN_ID_HEADER,
    EvidenceForwarder,
    ProxyFaultConfig,
    configured_evidence_target,
    valid_run_id,
)
from services.runtime.mcp_identity import REQUEST_RECORD_ID_KEY

HOP_BY_HOP_HEADERS = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailer",
        "transfer-encoding",
        "upgrade",
    }
)
FRAMING_HEADERS = frozenset({"host", "content-length"})
INTERNAL_HEADERS = frozenset({"x-asl-run-id", "x-asl-request-record-id"})
_RUN_ID: ContextVar[str | None] = ContextVar("proxy_run_id", default=None)
_REQUEST_RECORD: ContextVar[str | None] = ContextVar("proxy_request_record_id", default=None)

MODERN_VERSION = "2026-07-28"
MODERN_PROFILE = "mcp-http-2026-07-28"
LEGACY_VERSION = "2025-11-25"
NAMED_METHODS = {"tools/call", "resources/read", "prompts/get"}

METRICS: dict[str, Any] = {}
EVENTS: list[str] = []


def _request_record_id(headers: Any, body: dict[str, Any]) -> str | None:
    """Resolve the harness request-record id without touching business arguments.

    An explicit internal header wins; otherwise the non-sensitive identity key
    in JSON-RPC ``params._meta`` is used. The value is UUID-validated but its
    membership in the run is checked by the control plane.
    """

    candidate = headers.get("x-asl-request-record-id")
    if candidate is None:
        params = body.get("params")
        if isinstance(params, dict):
            meta = params.get("_meta")
            if isinstance(meta, dict):
                candidate = meta.get(REQUEST_RECORD_ID_KEY)
    return valid_run_id(candidate)


def reset_observations() -> None:
    METRICS.clear()
    METRICS.update(
        {
            "request_received": 0,
            "upstream_started": 0,
            "first_byte": None,
            "completed": None,
            "request_body_sha256": None,
            "upstream_body_sha256": None,
            "response_status": None,
            "response_content_type": None,
            "client_disconnected": False,
            "upstream_abort_attempted": False,
        }
    )
    EVENTS.clear()


reset_observations()


def _forward_request_headers(request: Request) -> dict[str, str]:
    return {
        key: value
        for key, value in request.headers.items()
        if key.lower() not in HOP_BY_HOP_HEADERS | FRAMING_HEADERS | INTERNAL_HEADERS
    }


def _forward_response_headers(upstream: httpx2.Response) -> dict[str, str]:
    return {
        key: value
        for key, value in upstream.headers.items()
        if key.lower() not in HOP_BY_HOP_HEADERS | FRAMING_HEADERS
    }


def _decode_name(value: str) -> str:
    if value.startswith("=?base64?") and value.endswith("?="):
        encoded = value[len("=?base64?") : -2]
        return base64.b64decode(encoded, validate=True).decode("utf-8")
    return value


def _jsonrpc_error(
    request_id: Any, code: int, message: str, status_code: int = 400
) -> JSONResponse:
    return JSONResponse(
        {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}},
        status_code=status_code,
    )


def _find_param(body: dict[str, Any], name: str) -> tuple[bool, Any]:
    raw_params = body.get("params")
    params: dict[str, Any] = raw_params if isinstance(raw_params, dict) else {}
    sources: list[dict[str, Any]] = []
    arguments = params.get("arguments")
    if isinstance(arguments, dict):
        # The MCP SDK executes params.arguments; a decoy top-level parameter
        # must not satisfy a Mcp-Param-* header.
        sources.append(arguments)
    sources.append(params)
    normalized = name.lower().replace("-", "_")
    for source in sources:
        for key, value in source.items():
            if key.lower().replace("-", "_") == normalized:
                return True, value
    return False, None


def _header_value_matches(value: Any, header: str) -> bool:
    if isinstance(value, bool):
        return header.lower() in {"true", "false"} and header.lower() == str(value).lower()
    if isinstance(value, int):
        return header == str(value)
    if isinstance(value, str):
        return header == value
    return False


def _validate_mcp_params(headers: Any, body: dict[str, Any]) -> tuple[bool, str | None]:
    for key, value in headers.items():
        if not key.lower().startswith("mcp-param-"):
            continue
        name = key[len("mcp-param-") :]
        found, expected = _find_param(body, name)
        if not found:
            # Without the tool's x-mcp-header annotation the proxy cannot know
            # whether this parameter belongs to the request; forward it untouched.
            continue
        try:
            decoded = _decode_name(value)
        except (ValueError, UnicodeDecodeError):
            return False, f"invalid Base64 sentinel for {key}"
        if not _header_value_matches(expected, decoded):
            return False, f"{key} does not match the JSON-RPC parameter"
    return True, None


def _validate_modern(
    headers: Any,
    body: dict[str, Any],
    *,
    require_modern: bool = False,
) -> tuple[bool, str | None]:
    version = headers.get("mcp-protocol-version")
    method = body.get("method")
    if version != MODERN_VERSION:
        # A proxy configured for a modern target requires the version header.
        # Without that configuration, legacy traffic must remain usable.
        if require_modern:
            return False, "MCP-Protocol-Version is required for modern target"
        return True, None
    accept = headers.get("accept", "")
    if "application/json" not in accept or "text/event-stream" not in accept:
        return False, "Accept must include application/json and text/event-stream"
    if headers.get("mcp-method") != method:
        return False, "Mcp-Method does not match JSON-RPC method"
    meta_version = (
        body.get("params", {}).get("_meta", {}).get("io.modelcontextprotocol/protocolVersion")
        if isinstance(body.get("params"), dict)
        else None
    )
    if meta_version is not None and meta_version != version:
        return False, "MCP-Protocol-Version does not match body metadata"
    if method in NAMED_METHODS:
        params = body.get("params") or {}
        expected_name = params.get("name") or params.get("uri")
        header_name = headers.get("mcp-name")
        if expected_name is None or header_name is None:
            return False, "Mcp-Name is required for this method"
        try:
            decoded_name = _decode_name(header_name)
        except (ValueError, UnicodeDecodeError):
            return False, "invalid Base64 sentinel for Mcp-Name"
        if decoded_name != expected_name:
            return False, "Mcp-Name does not match body name/uri"
    return _validate_mcp_params(headers, body)


def _fault_attempt_targets(fault: dict[str, Any]) -> set[int] | None:
    """Return the fault's targeted logical attempt numbers, if declared."""

    raw_params = fault.get("params")
    params: dict[str, Any] = raw_params if isinstance(raw_params, dict) else {}
    if "attempt_no" in params:
        value = params["attempt_no"]
        return {value} if isinstance(value, int) and not isinstance(value, bool) else set()
    if "attempt_numbers" in params:
        values = params["attempt_numbers"]
        if not isinstance(values, list):
            return set()
        return {value for value in values if isinstance(value, int) and not isinstance(value, bool)}
    return None


def _fault_matches(
    fault: dict[str, Any] | None,
    body: dict[str, Any],
    *,
    attempt_no: int | None = None,
) -> bool:
    if fault is None:
        return False
    method_filter = (fault.get("params") or {}).get("method")
    if method_filter is not None and body.get("method") != method_filter:
        return False
    targets = _fault_attempt_targets(fault)
    return targets is None or attempt_no in targets


async def _drain(upstream: httpx2.Response, client: httpx2.AsyncClient) -> None:
    try:
        await upstream.aread()
    finally:
        await upstream.aclose()
        await client.aclose()


def build_proxy_app(
    upstream_url: str,
    *,
    fault: dict[str, Any] | None = None,
    mode: str = "strict",
    protocol_profile: str | None = None,
    event_sink: Callable[[dict[str, Any]], None] | None = None,
    evidence_forwarder: EvidenceForwarder | None = None,
    fault_config: ProxyFaultConfig | None = None,
) -> Starlette:
    """Build the Gate 2 proxy. ``fault`` is a single proxy-layer fault.

    ``event_sink`` receives structured, append-only proxy observations. It is
    how a control-plane run records proxy-originated evidence instead of
    synthesizing the same event in the worker.
    """

    if fault is not None and fault.get("layer") != "proxy":
        raise ValueError("Gate 2 proxy only accepts proxy-layer faults")
    if fault is not None and fault.get("type") not in {
        "drop_before_forward",
        "return_timeout_to_client",
        "drop_response_after_commit",
    }:
        raise ValueError(f"unsupported proxy fault: {fault.get('type')}")
    fault_fires: dict[str, int] = {}
    issue_refund_calls = 0

    forwarder = evidence_forwarder
    fault_config_client = fault_config
    if forwarder is None or fault_config_client is None:
        target = configured_evidence_target()
        if target is not None:
            if forwarder is None:
                forwarder = EvidenceForwarder(*target)
            if fault_config_client is None:
                fault_config_client = ProxyFaultConfig(*target)

    def emit(event_type: str, **attributes: Any) -> None:
        EVENTS.append(event_type)
        event = {"event_type": event_type, "attributes": attributes}
        record_id = _REQUEST_RECORD.get()
        if record_id is not None:
            event["mcp_request_record_id"] = record_id
        if event_sink is not None:
            event_sink(event)
        run_id = _RUN_ID.get()
        if forwarder is not None and run_id is not None:
            forwarder.submit(run_id, event)

    async def handle_mcp(request: Request) -> Response:
        nonlocal issue_refund_calls
        _RUN_ID.set(valid_run_id(request.headers.get(RUN_ID_HEADER)))
        run_id = _RUN_ID.get()
        # Reject duplicate security-relevant headers instead of validating the
        # first and forwarding the last.
        for header_name in (
            "mcp-protocol-version",
            "mcp-method",
            "mcp-name",
        ):
            if len(request.headers.getlist(header_name)) > 1:
                return _jsonrpc_error(None, -32020, f"duplicate {header_name} header")
        for header_name in request.headers:
            if (
                header_name.lower().startswith("mcp-param-")
                and len(request.headers.getlist(header_name)) > 1
            ):
                return _jsonrpc_error(None, -32020, f"duplicate {header_name} header")
        body = await request.body()
        METRICS["request_received"] += 1
        METRICS["request_body_sha256"] = hashlib.sha256(body).hexdigest()

        body_doc: dict[str, Any] = {}
        if body:
            try:
                parsed = json.loads(body)
                if isinstance(parsed, dict):
                    body_doc = parsed
            except json.JSONDecodeError:
                return _jsonrpc_error(None, -32700, "Parse error")

        _REQUEST_RECORD.set(_request_record_id(request.headers, body_doc))

        raw_params = body_doc.get("params")
        if raw_params is not None and not isinstance(raw_params, dict):
            emit("proxy.request.rejected", reason="InvalidParams")
            return _jsonrpc_error(
                body_doc.get("id"),
                -32602,
                "Invalid params: params must be an object",
                status_code=200,
            )
        if mode == "strict":
            valid, reason = _validate_modern(
                request.headers,
                body_doc,
                require_modern=protocol_profile in {MODERN_VERSION, MODERN_PROFILE},
            )
            if not valid:
                emit("proxy.header_body.mismatch", reason=reason or "HeaderMismatch")
                return _jsonrpc_error(body_doc.get("id"), -32020, reason or "HeaderMismatch")
        params = body_doc.get("params")
        tool_name = (
            params.get("name")
            if isinstance(params, dict) and isinstance(params.get("name"), str)
            else None
        )
        tool_call_attempt: int | None = None
        if body_doc.get("method") == "tools/call" and tool_name == "issue_refund":
            issue_refund_calls += 1
            tool_call_attempt = issue_refund_calls
        emit(
            "proxy.request.received",
            jsonrpc_request_id=body_doc.get("id"),
            method=body_doc.get("method"),
            tool_name=tool_name,
            attempt_no=tool_call_attempt,
            protocol_version=request.headers.get("mcp-protocol-version"),
        )
        emit("proxy.headers.validated", method=body_doc.get("method"), tool_name=tool_name)

        request_fault = fault
        if request_fault is None and fault_config_client is not None and run_id is not None:
            request_fault = await fault_config_client.fault_for(run_id)
        active_fault = None
        fire_key = ""
        if request_fault is not None and _fault_matches(
            request_fault, body_doc, attempt_no=tool_call_attempt
        ):
            fire_key = f"{run_id or 'static'}:{request_fault.get('id')}"
            request_max = max(1, int(request_fault.get("max_fires", 1)))
            if fault_fires.get(fire_key, 0) < request_max:
                active_fault = request_fault
        if active_fault is not None and active_fault["type"] == "drop_before_forward":
            fault_fires[fire_key] = fault_fires.get(fire_key, 0) + 1
            emit(
                "proxy.fault.fired",
                fault_id=str(active_fault.get("id")),
                fault_type=str(active_fault.get("type")),
                execution_origin="PROXY",
                route="proxy",
                fire_index=fault_fires[fire_key],
                attempt_no=tool_call_attempt,
                trigger_observed=True,
                mcp_call_skipped=True,
            )
            METRICS["response_status"] = 503
            return JSONResponse({"error": "FAULT_BEFORE_FORWARD"}, status_code=503)

        client = httpx2.AsyncClient(timeout=60.0)
        upstream_request = client.build_request(
            "POST",
            upstream_url,
            content=body,
            headers=_forward_request_headers(request),
        )
        METRICS["upstream_body_sha256"] = hashlib.sha256(upstream_request.content).hexdigest()
        METRICS["upstream_started"] += 1
        emit("proxy.upstream.request.started", method=body_doc.get("method"), tool_name=tool_name)
        try:
            upstream = await client.send(upstream_request, stream=True)
        except BaseException:
            await client.aclose()
            raise

        METRICS["response_status"] = upstream.status_code
        METRICS["response_content_type"] = upstream.headers.get("content-type")

        if active_fault is not None and active_fault["type"] == "return_timeout_to_client":
            # The trigger is server acceptance/commit. An upstream error is not
            # evidence that the server accepted the call, so do not inject. The
            # proxy treats a 2xx response as the accepted trigger; it does not
            # parse the body or wait for the producer event.
            if 200 <= upstream.status_code < 300:
                fault_fires[fire_key] = fault_fires.get(fire_key, 0) + 1
                at_ms = int(active_fault.get("at_ms", 0))
                await asyncio.sleep(at_ms / 1000.0)
                emit(
                    "client.timeout.observed",
                    fault_id=str(active_fault.get("id")),
                    fault_type=str(active_fault.get("type")),
                    execution_origin="PROXY",
                    route="proxy",
                    fire_index=fault_fires[fire_key],
                    attempt_no=tool_call_attempt,
                    trigger_observed=True,
                    local_response_lost=True,
                )
                emit(
                    "proxy.fault.fired",
                    fault_id=str(active_fault.get("id")),
                    fault_type=str(active_fault.get("type")),
                    execution_origin="PROXY",
                    route="proxy",
                    fire_index=fault_fires[fire_key],
                    attempt_no=tool_call_attempt,
                    trigger_observed=True,
                    local_response_lost=True,
                )
                asyncio.create_task(_drain(upstream, client))
                return JSONResponse({"error": "FAULT_CLIENT_TIMEOUT"}, status_code=504)
            active_fault = None

        if active_fault is not None and active_fault["type"] == "drop_response_after_commit":
            await upstream.aread()
            METRICS["completed"] = time.monotonic()
            emit("proxy.response.completed", http_status=upstream.status_code)
            if 200 <= upstream.status_code < 300:
                fault_fires[fire_key] = fault_fires.get(fire_key, 0) + 1
                emit(
                    "proxy.response.dropped",
                    fault_id=str(active_fault.get("id")),
                    fault_type=str(active_fault.get("type")),
                    execution_origin="PROXY",
                    route="proxy",
                    fire_index=fault_fires[fire_key],
                    attempt_no=tool_call_attempt,
                    trigger_observed=True,
                    local_response_lost=True,
                )
                emit(
                    "proxy.fault.fired",
                    fault_id=str(active_fault.get("id")),
                    fault_type=str(active_fault.get("type")),
                    execution_origin="PROXY",
                    route="proxy",
                    fire_index=fault_fires[fire_key],
                    attempt_no=tool_call_attempt,
                    trigger_observed=True,
                    local_response_lost=True,
                )
                await upstream.aclose()
                await client.aclose()
                return JSONResponse({"error": "FAULT_RESPONSE_LOST"}, status_code=504)
            # The upstream rejected the call, so no commit trigger was observed.
            # Forward the already-buffered response unchanged.
            response = Response(
                content=upstream.content,
                status_code=upstream.status_code,
                headers=_forward_response_headers(upstream),
            )
            await upstream.aclose()
            await client.aclose()
            return response

        async def stream_body() -> AsyncIterator[bytes]:
            try:
                async for chunk in upstream.aiter_raw():
                    if METRICS["first_byte"] is None:
                        METRICS["first_byte"] = time.monotonic()
                        emit("proxy.response.first_byte", http_status=upstream.status_code)
                    yield chunk
                METRICS["completed"] = time.monotonic()
                emit("proxy.response.completed", http_status=upstream.status_code)
            except (asyncio.CancelledError, GeneratorExit):
                METRICS["client_disconnected"] = True
                METRICS["upstream_abort_attempted"] = True
                emit("proxy.client_stream.closed", upstream_abort_requested=True)
                emit("proxy.upstream.abort.requested")
                raise
            finally:
                await upstream.aclose()
                await client.aclose()

        return StreamingResponse(
            stream_body(),
            status_code=upstream.status_code,
            headers=_forward_response_headers(upstream),
        )

    async def handle_transport(request: Request) -> Response:
        """Forward the legacy MCP GET back-channel and DELETE termination.

        Faults target JSON-RPC POST semantics, so they are not injected here;
        the stream and termination are passed through transparently.
        """
        method = request.method
        client = httpx2.AsyncClient(timeout=60.0)
        upstream_request = client.build_request(
            method, upstream_url, headers=_forward_request_headers(request)
        )
        emit("proxy.upstream.request.started", method=method, tool_name=None)
        try:
            upstream = await client.send(upstream_request, stream=True)
        except BaseException:
            await client.aclose()
            raise
        METRICS["response_status"] = upstream.status_code
        emit("proxy.response.completed", http_status=upstream.status_code, method=method)

        async def stream_body() -> AsyncIterator[bytes]:
            try:
                async for chunk in upstream.aiter_raw():
                    yield chunk
            finally:
                await upstream.aclose()
                await client.aclose()

        return StreamingResponse(
            stream_body(),
            status_code=upstream.status_code,
            headers=_forward_response_headers(upstream),
        )

    return Starlette(
        routes=[
            Route("/mcp", handle_mcp, methods=["POST"]),
            Route("/mcp", handle_transport, methods=["GET", "DELETE"]),
            Route("/health", lambda _request: JSONResponse({"status": "ok"})),
        ]
    )
