"""Raw ASGI HTTP/SSE captures for the Gate 0 evidence report.

These tests do not replace the SDK-level assertions; they preserve the exact
response content type and body chunks that the fixture server emitted.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Iterator
from typing import Any

import pytest
from mcp.client import Client

from services.mcp_fixture import build_server, make_app
from tests.protocol.capture import CaptureMiddleware, HttpRecord
from tests.protocol.helpers import wait_until
from tests.protocol.uvicorn_runner import start_asgi_app, stop_asgi_app

pytestmark = pytest.mark.protocol

ProgressEvent = tuple[float, float | None, str | None]


@contextlib.contextmanager
def running_captured_fixture(
    *,
    json_response: bool = False,
    stateless_http: bool = False,
) -> Iterator[tuple[str, Any, CaptureMiddleware]]:
    server, state = build_server(
        json_response=json_response,
        stateless_http=stateless_http,
    )
    capture = CaptureMiddleware(make_app(server))
    running = start_asgi_app(capture)
    try:
        yield f"{running.base_url}/mcp", state, capture
    finally:
        stop_asgi_app(running)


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


def _print_capture(label: str, records: list[HttpRecord]) -> None:
    print(f"=== RAW CAPTURE {label} ===")
    for record in records:
        print(f"{record.method} {record.path} status={record.status}")
        print(f"content-type: {record.content_type or '(none)'}")
        print("body:")
        # SSE on the wire uses CRLF; render it as LF so the evidence artifact is
        # a plain-LF text file (the structured frames are unchanged).
        print(record.body_text(limit=4000).replace("\r\n", "\n"))
        print("=== END RECORD ===")


async def test_modern_request_scoped_sse_raw_capture() -> None:
    with running_captured_fixture(
        json_response=False,
        stateless_http=False,
    ) as (url, state, capture):
        events: list[ProgressEvent] = []
        async with Client(url, mode="auto") as client:
            assert client.protocol_version == "2026-07-28"
            task = _start_slow_call(client, events)
            assert await wait_until(lambda: bool(events), 5.0)
            await _cancel(task)
            assert await wait_until(lambda: bool(state["cancelled"]), 2.0)

    progress_records = capture.find(
        content_type_contains="text/event-stream",
        body_contains="notifications/progress",
    )
    assert progress_records, "no text/event-stream response carrying progress was captured"
    _print_capture("modern SSE", progress_records)


async def test_modern_json_response_raw_capture() -> None:
    with running_captured_fixture(
        json_response=True,
        stateless_http=False,
    ) as (url, state, capture):
        async with Client(url, mode="auto") as client:
            assert client.protocol_version == "2026-07-28"
            result = await client.call_tool("echo", {"value": "json-mode"})
            assert "json-mode" in "".join(getattr(item, "text", "") for item in result.content)

    json_records = capture.find(content_type_contains="application/json")
    assert json_records, "no application/json response was captured with json_response=True"
    assert all("notifications/progress" not in record.body_text() for record in capture.records), (
        "progress notification leaked into a JSON response"
    )
    _print_capture("modern JSON", json_records)
    assert state["cancelled"] is False


async def test_legacy_stateful_raw_capture() -> None:
    with running_captured_fixture(
        json_response=False,
        stateless_http=False,
    ) as (url, state, capture):
        events: list[ProgressEvent] = []
        async with Client(url, mode="legacy") as client:
            assert client.protocol_version == "2025-11-25"
            task = _start_slow_call(client, events)
            assert await wait_until(lambda: bool(events), 5.0)
            await _cancel(task)
            assert await wait_until(lambda: bool(state["cancelled"]), 2.0)

    progress_records = capture.find(body_contains="notifications/progress")
    assert progress_records, "no legacy response carrying progress was captured"
    _print_capture("legacy stateful", progress_records)
