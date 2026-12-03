"""Request-scoped SSE cancellation and negative controls.

Modern (2026-07-28) request-scoped SSE is expected to treat a client stream
close as cancellation. JSON responses and legacy stateless HTTP are expected
NOT to cancel the handler; those assertions are negative controls.
"""

from __future__ import annotations

import asyncio
import contextlib
from typing import Any

import pytest
from mcp.client import Client

from tests.protocol.helpers import wait_until

pytestmark = pytest.mark.protocol

ProgressEvent = tuple[float, float | None, str | None]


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


def _assert_accepted_progress(events: list[ProgressEvent]) -> None:
    assert events, "expected at least one progress notification"
    assert events[0] == (1.0, 10.0, "accepted")


async def test_modern_sse_stream_close_cancels_handler(
    fixture_server_factory: Any,
) -> None:
    url, state = fixture_server_factory(json_response=False, stateless_http=False)
    events: list[ProgressEvent] = []
    async with Client(url, mode="auto") as client:
        assert client.protocol_version == "2026-07-28"
        task = _start_slow_call(client, events)

        assert await wait_until(lambda: state["progress"] == 1, 5.0), (
            "server tool never reached report_progress"
        )
        assert await wait_until(lambda: bool(events), 5.0), (
            "client received no progress notification over request-scoped SSE"
        )
        _assert_accepted_progress(events)
        print(f"MODERN SSE PROGRESS EVENTS {events}")

        await _cancel(task)
        assert await wait_until(lambda: bool(state["cancelled"]), 2.0), (
            "server handler did not observe cancellation after client stream close"
        )
    assert state["finished"] is False


async def test_modern_json_response_does_not_cancel_handler(
    fixture_server_factory: Any,
) -> None:
    url, state = fixture_server_factory(json_response=True, stateless_http=False)
    events: list[ProgressEvent] = []
    async with Client(url, mode="auto") as client:
        assert client.protocol_version == "2026-07-28"
        task = _start_slow_call(client, events)

        assert await wait_until(lambda: state["progress"] == 1, 5.0), (
            "server tool never reached report_progress"
        )
        # Negative control: JSON responses cannot carry progress notifications.
        assert await wait_until(lambda: bool(events), 0.5) is False, (
            "unexpected progress notification on a JSON response"
        )
        print(f"MODERN JSON PROGRESS EVENTS {events}")

        await _cancel(task)
        assert await wait_until(lambda: bool(state["cancelled"]), 2.0) is False, (
            "handler cancellation observed with json_response=True (unexpected)"
        )
    assert state["finished"] is False


async def test_legacy_stateful_client_cancel_observes_handler_cancellation(
    fixture_server_factory: Any,
) -> None:
    url, state = fixture_server_factory(json_response=False, stateless_http=False)
    events: list[ProgressEvent] = []
    async with Client(url, mode="legacy") as client:
        assert client.protocol_version == "2025-11-25"
        task = _start_slow_call(client, events)

        assert await wait_until(lambda: state["progress"] == 1, 5.0), (
            "server tool never reached report_progress"
        )
        assert await wait_until(lambda: bool(events), 5.0), (
            "client received no legacy progress notification"
        )
        _assert_accepted_progress(events)
        print(f"LEGACY STATEFUL PROGRESS EVENTS {events}")

        await _cancel(task)
        assert await wait_until(lambda: bool(state["cancelled"]), 2.0), (
            "server handler did not observe cancellation on legacy stateful HTTP"
        )
    assert state["finished"] is False


async def test_legacy_stateless_http_does_not_cancel_handler(
    fixture_server_factory: Any,
) -> None:
    url, state = fixture_server_factory(json_response=False, stateless_http=True)
    events: list[ProgressEvent] = []
    async with Client(url, mode="legacy") as client:
        assert client.protocol_version == "2025-11-25"
        task = _start_slow_call(client, events)

        assert await wait_until(lambda: state["progress"] == 1, 5.0), (
            "server tool never reached report_progress"
        )
        # Observation only: the legacy stateless wire may still deliver progress on
        # the request-scoped stream. Gate 0 only requires that it does not cancel.
        await wait_until(lambda: bool(events), 0.5)
        print(f"LEGACY STATELESS PROGRESS EVENTS {events}")

        await _cancel(task)
        assert await wait_until(lambda: bool(state["cancelled"]), 2.0) is False, (
            "handler cancellation observed with stateless_http=True (unexpected)"
        )
    assert state["finished"] is False
