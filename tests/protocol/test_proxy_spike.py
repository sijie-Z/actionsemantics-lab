"""Transparent proxy spike tests.

Gate 0 only claims no-fault forwarding: JSON and SSE arrive incrementally, the
request body is not rewritten, and first-byte precedes completion. Byte-hash
equality compares the body received by the proxy with the body sent upstream;
it proves transparency at the proxy, not intent beyond the client boundary.
Upstream cancellation propagation is recorded as an observation, never asserted.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import Iterator
from typing import Any

import pytest
from mcp.client import Client

from services.proxy import spike
from tests.protocol.helpers import wait_until
from tests.protocol.uvicorn_runner import start_asgi_app, stop_asgi_app

pytestmark = pytest.mark.protocol

ProgressEvent = tuple[float, float | None, str | None]


def _result_text(result: object) -> str:
    content = getattr(result, "content", [])
    return "".join(getattr(item, "text", "") for item in content)


@contextlib.contextmanager
def running_proxy(upstream_url: str) -> Iterator[str]:
    running = start_asgi_app(spike.build_proxy_app(upstream_url))
    try:
        yield f"{running.base_url}/mcp"
    finally:
        stop_asgi_app(running)


def _start_slow_call(
    client: Client,
    events: list[ProgressEvent],
    progress_times: list[float] | None = None,
) -> asyncio.Task[Any]:
    async def on_progress(
        progress: float,
        total: float | None,
        message: str | None,
    ) -> None:
        events.append((progress, total, message))
        if progress_times is not None:
            progress_times.append(time.monotonic())

    return asyncio.create_task(client.call_tool("slow_refund", {}, progress_callback=on_progress))


async def test_proxy_forwards_echo_without_rewriting_body(
    fixture_server_factory: Any,
) -> None:
    upstream_url, _state = fixture_server_factory()
    with running_proxy(upstream_url) as proxy_url:
        spike.reset_metrics()
        async with Client(proxy_url, mode="auto") as client:
            assert client.protocol_version == "2026-07-28"
            tools = await client.list_tools()
            assert "echo" in {tool.name for tool in tools.tools}

            spike.reset_metrics()
            result = await client.call_tool("echo", {"value": "via-proxy"})
            assert "via-proxy" in _result_text(result)

        assert await wait_until(lambda: spike.METRICS["completed"] is not None, 30.0)
        assert spike.METRICS["response_status"] == 200
        assert spike.METRICS["request_body_sha256"] is not None
        assert spike.METRICS["request_body_sha256"] == spike.METRICS["upstream_body_sha256"], (
            "proxy rewrote the forwarded request body"
        )


async def test_proxy_streams_sse_and_reports_first_byte_before_completion(
    fixture_server_factory: Any,
) -> None:
    upstream_url, state = fixture_server_factory()
    with running_proxy(upstream_url) as proxy_url:
        async with Client(proxy_url, mode="auto") as client:
            assert client.protocol_version == "2026-07-28"
            await client.list_tools()

            spike.reset_metrics()
            events: list[ProgressEvent] = []
            progress_times: list[float] = []
            result = await asyncio.wait_for(
                _start_slow_call(client, events, progress_times),
                timeout=35.0,
            )
            client_completed_at = time.monotonic()
            assert _result_text(result) == "refund_finished"
            assert events and events[0] == (1.0, 10.0, "accepted"), (
                "progress notification did not pass through the proxy"
            )
            assert progress_times, "client never observed a progress notification"
            assert progress_times[0] < client_completed_at, (
                "client received progress only at/after call completion"
            )
            print(
                "PROXY CLIENT TIMING "
                f"first_progress={progress_times[0]:.3f} "
                f"completed={client_completed_at:.3f} "
                f"delta_s={client_completed_at - progress_times[0]:.3f}"
            )

        assert await wait_until(lambda: spike.METRICS["completed"] is not None, 30.0)
        first_byte = spike.METRICS["first_byte"]
        completed = spike.METRICS["completed"]
        assert first_byte is not None, "proxy never observed an upstream byte"
        assert completed is not None, "proxy never observed upstream completion"
        assert first_byte < completed
        assert spike.METRICS["response_status"] == 200
        assert "text/event-stream" in (spike.METRICS["response_content_type"] or "")
        assert spike.METRICS["request_body_sha256"] == spike.METRICS["upstream_body_sha256"], (
            "proxy rewrote the forwarded request body"
        )
        assert state["finished"] is True
        print(f"PROXY METRICS {spike.METRICS}")


async def test_proxy_records_disconnect_and_abort_attempt_as_separate_events(
    fixture_server_factory: Any,
) -> None:
    upstream_url, state = fixture_server_factory()
    with running_proxy(upstream_url) as proxy_url:
        async with Client(proxy_url, mode="auto") as client:
            assert client.protocol_version == "2026-07-28"
            await client.list_tools()

            spike.reset_metrics()
            events: list[ProgressEvent] = []
            task = _start_slow_call(client, events)
            assert await wait_until(lambda: bool(events), 10.0), (
                "progress did not arrive through the proxy"
            )

            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

            client_disconnected = await wait_until(
                lambda: bool(spike.METRICS["client_disconnected"]), 5.0
            )
            upstream_abort_attempted = bool(spike.METRICS["upstream_abort_attempted"])

            # Observation only: Gate 0 does not require upstream cancellation to
            # propagate through the proxy.
            upstream_cancelled = await wait_until(lambda: bool(state["cancelled"]), 2.0)
            spike.METRICS["upstream_cancellation_observed"] = upstream_cancelled
            print(
                "PROXY OBSERVATION "
                f"client_disconnected={client_disconnected} "
                f"upstream_abort_attempted={upstream_abort_attempted} "
                f"upstream_cancelled={upstream_cancelled}"
            )

            assert client_disconnected, "proxy did not observe the client disconnect"
            assert upstream_abort_attempted, "proxy did not attempt to abort upstream"
