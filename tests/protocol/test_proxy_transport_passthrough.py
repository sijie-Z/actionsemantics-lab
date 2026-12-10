"""The proxy forwards the legacy MCP GET back-channel and DELETE termination."""

from __future__ import annotations

from collections.abc import AsyncIterator

import httpx2
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import Response, StreamingResponse
from starlette.routing import Route

from services.proxy.app import build_proxy_app
from tests.protocol.uvicorn_runner import start_asgi_app, stop_asgi_app

RUN_ID = "44444444-4444-4444-8444-444444444444"
REQUEST_RECORD_ID = "55555555-5555-4555-8555-555555555555"


def _upstream() -> Starlette:
    async def mcp_transport(request: Request) -> Response:
        if request.method == "DELETE":
            return Response(status_code=204)
        saw_run = request.headers.get("x-asl-run-id", "none")
        saw_record = request.headers.get("x-asl-request-record-id", "none")

        async def stream() -> AsyncIterator[bytes]:
            yield b"event: message\n"
            yield b"data: {}\n\n"

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"X-Saw-Run": saw_run, "X-Saw-Record": saw_record},
        )

    return Starlette(routes=[Route("/mcp", mcp_transport, methods=["GET", "DELETE"])])


async def test_get_backchannel_is_forwarded_and_internal_headers_are_stripped() -> None:
    upstream = start_asgi_app(_upstream())
    proxy = start_asgi_app(build_proxy_app(f"{upstream.base_url}/mcp"))
    try:
        async with httpx2.AsyncClient(timeout=5.0) as client:
            response = await client.get(
                f"{proxy.base_url}/mcp",
                headers={
                    "accept": "text/event-stream",
                    "x-asl-run-id": RUN_ID,
                    "x-asl-request-record-id": REQUEST_RECORD_ID,
                },
            )
        assert response.status_code == 200, response.text
        assert response.headers["content-type"].startswith("text/event-stream")
        assert "event: message" in response.text
        assert response.headers["x-saw-run"] == "none"
        assert response.headers["x-saw-record"] == "none"
    finally:
        stop_asgi_app(proxy)
        stop_asgi_app(upstream)


async def test_delete_termination_is_forwarded() -> None:
    upstream = start_asgi_app(_upstream())
    proxy = start_asgi_app(build_proxy_app(f"{upstream.base_url}/mcp"))
    try:
        async with httpx2.AsyncClient(timeout=5.0) as client:
            response = await client.delete(f"{proxy.base_url}/mcp")
        assert response.status_code == 204, response.text
    finally:
        stop_asgi_app(proxy)
        stop_asgi_app(upstream)
