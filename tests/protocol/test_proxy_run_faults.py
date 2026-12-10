"""The standalone proxy applies a run's fault fetched from the control API."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, ClassVar

import httpx2
import pytest
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from services.proxy.app import build_proxy_app
from services.proxy.evidence import ProxyFaultConfig
from tests.protocol.uvicorn_runner import start_asgi_app, stop_asgi_app

RUN_ID = "77777777-7777-4777-8777-777777777777"
FAULT = {
    "id": "FC-RUN-DROP",
    "layer": "proxy",
    "type": "drop_before_forward",
    "trigger": "proxy.request.received",
    "max_fires": 1,
    "params": {"method": "tools/call"},
}


class _ConfigServer(BaseHTTPRequestHandler):
    requests: ClassVar[list[str]] = []

    def do_GET(self) -> None:
        self.requests.append(self.path)
        body = json.dumps({"fault": FAULT}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args: Any) -> None:
        return


def _upstream() -> Starlette:
    async def handle(request: Request) -> JSONResponse:
        return JSONResponse({"jsonrpc": "2.0", "id": 1, "result": {"ok": True}})

    return Starlette(routes=[Route("/mcp", handle, methods=["POST"])])


def _request() -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "issue_refund", "arguments": {}},
    }


@pytest.fixture()
def config_server(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.delenv("ASL_PROXY_EVIDENCE_URL", raising=False)
    monkeypatch.delenv("ASL_PROXY_EVIDENCE_TOKEN", raising=False)
    _ConfigServer.requests = []
    httpd = HTTPServer(("127.0.0.1", 0), _ConfigServer)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd, _ConfigServer
    finally:
        httpd.shutdown()
        httpd.server_close()


async def test_run_fault_fires_once_then_forwards(config_server: Any) -> None:
    httpd, recorder = config_server
    upstream = start_asgi_app(_upstream())
    fault_config = ProxyFaultConfig(
        f"http://127.0.0.1:{httpd.server_port}", "token", ttl_seconds=60
    )
    proxy = start_asgi_app(
        build_proxy_app(
            f"{upstream.base_url}/mcp",
            fault_config=fault_config,
        )
    )
    try:
        async with httpx2.AsyncClient(timeout=5.0) as client:
            first = await client.post(
                f"{proxy.base_url}/mcp",
                json=_request(),
                headers={"x-asl-run-id": RUN_ID},
            )
            assert first.status_code == 503, first.text
            assert first.json() == {"error": "FAULT_BEFORE_FORWARD"}
            second = await client.post(
                f"{proxy.base_url}/mcp",
                json=_request(),
                headers={"x-asl-run-id": RUN_ID},
            )
            assert second.status_code == 200, second.text
            assert second.json()["result"] == {"ok": True}
    finally:
        stop_asgi_app(proxy)
        stop_asgi_app(upstream)
    assert recorder.requests == [f"/internal/runs/{RUN_ID}/proxy-config"]


async def test_requests_without_a_run_id_are_not_faulted(config_server: Any) -> None:
    httpd, recorder = config_server
    upstream = start_asgi_app(_upstream())
    fault_config = ProxyFaultConfig(
        f"http://127.0.0.1:{httpd.server_port}", "token", ttl_seconds=60
    )
    proxy = start_asgi_app(
        build_proxy_app(
            f"{upstream.base_url}/mcp",
            fault_config=fault_config,
        )
    )
    try:
        async with httpx2.AsyncClient(timeout=5.0) as client:
            response = await client.post(f"{proxy.base_url}/mcp", json=_request())
        assert response.status_code == 200, response.text
    finally:
        stop_asgi_app(proxy)
        stop_asgi_app(upstream)
    assert recorder.requests == []
