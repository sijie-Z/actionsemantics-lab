"""Minimal no-fault transparent MCP proxy spike (Gate 0 only).

Forwards ``POST /mcp`` to one upstream URL, streams the upstream response
(JSON or SSE) chunk by chunk, and records observable timings/hashes. It does
not parse or rewrite the JSON-RPC body, and it does not implement the strict
Header/Body validation or fault injection planned for Gate 2.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import os
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx2
import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import Response, StreamingResponse
from starlette.routing import Route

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

# Headers recomputed by the proxy hop. The request body is forwarded byte-for-byte
# and the response is re-chunked by Starlette, so the original framing headers do
# not apply.
FRAMING_HEADERS = frozenset({"host", "content-length"})

METRICS: dict[str, Any] = {}


def reset_metrics() -> None:
    """Reset module-level observations for the next proxied request."""
    METRICS.clear()
    METRICS.update(
        {
            "request_started": None,
            "first_byte": None,
            "completed": None,
            "request_body_sha256": None,
            "upstream_body_sha256": None,
            "response_status": None,
            "response_content_type": None,
            "client_disconnected": False,
            "upstream_abort_attempted": False,
            "upstream_cancellation_observed": None,
        }
    )


reset_metrics()


def _forward_request_headers(request: Request) -> dict[str, str]:
    headers = {
        key: value
        for key, value in request.headers.items()
        if key.lower() not in HOP_BY_HOP_HEADERS | FRAMING_HEADERS
    }
    return headers


def _forward_response_headers(upstream: httpx2.Response) -> dict[str, str]:
    return {
        key: value
        for key, value in upstream.headers.items()
        if key.lower() not in HOP_BY_HOP_HEADERS | FRAMING_HEADERS
    }


def build_proxy_app(upstream_url: str, *, timeout_seconds: float = 60.0) -> Starlette:
    """Build a Starlette app that transparently forwards ``POST /mcp``."""

    async def handle_mcp(request: Request) -> Response:
        body = await request.body()
        METRICS["request_started"] = time.monotonic()
        METRICS["request_body_sha256"] = hashlib.sha256(body).hexdigest()

        client = httpx2.AsyncClient(timeout=timeout_seconds)
        upstream_request = client.build_request(
            "POST",
            upstream_url,
            content=body,
            headers=_forward_request_headers(request),
        )
        METRICS["upstream_body_sha256"] = hashlib.sha256(upstream_request.content).hexdigest()

        try:
            upstream = await client.send(upstream_request, stream=True)
        except BaseException:
            await client.aclose()
            raise

        METRICS["response_status"] = upstream.status_code
        METRICS["response_content_type"] = upstream.headers.get("content-type")

        async def stream_body() -> AsyncIterator[bytes]:
            try:
                async for chunk in upstream.aiter_raw():
                    if METRICS["first_byte"] is None:
                        METRICS["first_byte"] = time.monotonic()
                    yield chunk
                METRICS["completed"] = time.monotonic()
            except (asyncio.CancelledError, GeneratorExit):
                # The downstream client went away. Closing the upstream response
                # in ``finally`` is the proxy's abort attempt; whether the target
                # observes a cancellation is a separate observation.
                METRICS["client_disconnected"] = True
                METRICS["upstream_abort_attempted"] = True
                raise
            finally:
                try:
                    await upstream.aclose()
                finally:
                    await client.aclose()

        return StreamingResponse(
            stream_body(),
            status_code=upstream.status_code,
            headers=_forward_response_headers(upstream),
        )

    return Starlette(routes=[Route("/mcp", handle_mcp, methods=["POST"])])


def main() -> None:
    parser = argparse.ArgumentParser(description="Gate 0 transparent MCP proxy spike")
    parser.add_argument(
        "--upstream",
        default=os.environ.get("ASL_PROXY_UPSTREAM"),
        help="Upstream MCP endpoint URL (default: ASL_PROXY_UPSTREAM)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("ASL_PROXY_PORT", "8787")),
    )
    args = parser.parse_args()
    if not args.upstream:
        raise SystemExit("--upstream or ASL_PROXY_UPSTREAM is required")
    uvicorn.run(build_proxy_app(args.upstream), host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
