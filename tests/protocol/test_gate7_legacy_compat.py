"""ASL-0204: legacy 2025-11-25 session and cancellation compatibility via proxy.

A legacy ``Client(mode="legacy")`` negotiates ``2025-11-25`` with the stateful
fixture server through the Gate 2 proxy, performs a basic tool call, and on
caller cancellation emits the legacy ``notifications/cancelled`` POST. The
proxy forwards that POST and the upstream handler observes cancellation.

The proxy forwards the legacy GET back-channel and DELETE session termination
transparently; raw transport forwarding is covered separately in
``test_proxy_transport_passthrough.py``. Basic request/response and
``notifications/cancelled`` over POST remain the ASL-0204 assertions here.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Iterator
from typing import Any

import httpx2
import pytest
from mcp.client import Client
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from services.proxy.app import build_proxy_app
from tests.protocol.helpers import wait_until
from tests.protocol.uvicorn_runner import start_asgi_app, stop_asgi_app

pytestmark = pytest.mark.protocol

ProgressEvent = tuple[float, float | None, str | None]


class _RequestCapture:
    """ASGI middleware recording POST bodies received by the proxy."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.bodies: list[str] = []

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("method") != "POST":
            await self.app(scope, receive, send)
            return

        chunks: list[bytes] = []

        async def capture_receive() -> Message:
            message = await receive()
            if message["type"] == "http.request":
                chunks.append(message.get("body", b""))
            return message

        await self.app(scope, capture_receive, send)
        self.bodies.append(b"".join(chunks).decode("utf-8", errors="replace"))


@contextlib.contextmanager
def running_proxy(
    upstream_url: str, events: list[dict[str, Any]] | None = None
) -> Iterator[tuple[str, _RequestCapture]]:
    """Run the Gate 2 proxy in-process and expose its ``/mcp`` endpoint."""
    sink = events.append if events is not None else None
    capture = _RequestCapture(build_proxy_app(upstream_url, event_sink=sink))
    running = start_asgi_app(capture)
    try:
        yield f"{running.base_url}/mcp", capture
    finally:
        stop_asgi_app(running)


def _result_text(result: object) -> str:
    content = getattr(result, "content", [])
    return "".join(getattr(item, "text", "") for item in content)


def _start_slow_call(
    client: Client,
    events: list[ProgressEvent],
) -> asyncio.Task[Any]:
    async def on_progress(
        progress: float,
        total: float | None,
        message: str | None,
    ) -> None:
        events.append((progress, total, message))

    return asyncio.create_task(client.call_tool("slow_refund", {}, progress_callback=on_progress))


async def _cancel(task: asyncio.Task[Any]) -> None:
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


async def test_legacy_2025_11_25_basic_tool_call_through_proxy(
    fixture_server_factory: Any,
) -> None:
    upstream_url, _state = fixture_server_factory(json_response=False, stateless_http=False)
    with running_proxy(upstream_url) as (proxy_url, _capture):
        async with Client(proxy_url, mode="legacy") as client:
            assert client.protocol_version == "2025-11-25"
            tools = await client.list_tools()
            assert "echo" in {tool.name for tool in tools.tools}

            result = await client.call_tool("echo", {"value": "legacy-via-proxy"})
            assert "legacy-via-proxy" in _result_text(result)


async def test_legacy_2025_11_25_cancel_notification_reaches_upstream_handler(
    fixture_server_factory: Any,
) -> None:
    upstream_url, state = fixture_server_factory(json_response=False, stateless_http=False)
    events: list[ProgressEvent] = []
    with running_proxy(upstream_url) as (proxy_url, capture):
        async with Client(proxy_url, mode="legacy") as client:
            assert client.protocol_version == "2025-11-25"
            task = _start_slow_call(client, events)

            assert await wait_until(lambda: state["progress"] == 1, 5.0), (
                "server tool never reached report_progress through the proxy"
            )
            assert await wait_until(lambda: bool(events), 5.0), (
                "client received no legacy progress notification through the proxy"
            )
            assert events[0] == (1.0, 10.0, "accepted")
            print(f"LEGACY PROXY PROGRESS EVENTS {events}")

            await _cancel(task)
            assert await wait_until(lambda: bool(state["cancelled"]), 3.0), (
                "legacy cancellation did not reach the handler through the proxy"
            )
            assert await wait_until(
                lambda: any("notifications/cancelled" in body for body in capture.bodies), 3.0
            ), "legacy notifications/cancelled POST was not forwarded through the proxy"
    assert state["finished"] is False


async def test_malformed_params_are_rejected_as_invalid_params() -> None:
    events: list[dict[str, Any]] = []
    # A dead upstream proves the request is rejected before any forwarding.
    with running_proxy("http://127.0.0.1:9/mcp", events=events) as (proxy_url, _capture):
        async with httpx2.AsyncClient(timeout=5.0) as client:
            response = await client.post(
                proxy_url,
                json={
                    "jsonrpc": "2.0",
                    "id": 7,
                    "method": "tools/call",
                    "params": "not-an-object",
                },
            )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["jsonrpc"] == "2.0"
    assert body["id"] == 7
    assert body["error"]["code"] == -32602
    assert "params" in body["error"]["message"]
    assert [event["event_type"] for event in events] == ["proxy.request.rejected"]
    assert events[0]["attributes"] == {"reason": "InvalidParams"}
