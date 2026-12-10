"""Standalone proxy forwards run-scoped evidence when configured."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, ClassVar

import httpx2

from services.proxy.app import build_proxy_app
from services.proxy.evidence import EvidenceForwarder
from tests.protocol.uvicorn_runner import start_asgi_app, stop_asgi_app

RUN_ID = "22222222-2222-4222-8222-222222222222"
REQUEST_RECORD_ID = "33333333-3333-4333-8333-333333333333"


class _Recorder(BaseHTTPRequestHandler):
    requests: ClassVar[list[tuple[str, str, str]]] = []
    lock = threading.Lock()

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length).decode("utf-8")
        with self.lock:
            self.requests.append((self.path, self.headers.get("Authorization", ""), body))
        self.send_response(202)
        self.end_headers()

    def log_message(self, *_args: Any) -> None:
        return


def _start_recorder() -> tuple[HTTPServer, type[_Recorder]]:
    _Recorder.requests = []
    server = HTTPServer(("127.0.0.1", 0), _Recorder)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, _Recorder


def _wait_for(predicate: Any, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return False


def _malformed_params_request() -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": 7,
        "method": "tools/call",
        "params": "not-an-object",
    }


async def test_rejected_event_is_forwarded_for_the_run_header() -> None:
    server, recorder = _start_recorder()
    forwarder = EvidenceForwarder(f"http://127.0.0.1:{server.server_port}", "evidence-token")
    running = start_asgi_app(
        build_proxy_app("http://127.0.0.1:9/mcp", evidence_forwarder=forwarder)
    )
    try:
        async with httpx2.AsyncClient(timeout=5.0) as client:
            response = await client.post(
                f"{running.base_url}/mcp",
                json=_malformed_params_request(),
                headers={
                    "x-asl-run-id": RUN_ID,
                    "x-asl-request-record-id": REQUEST_RECORD_ID,
                },
            )
        assert response.status_code == 200, response.text
        assert _wait_for(lambda: bool(recorder.requests)), "no evidence was forwarded"
        path, authorization, body = recorder.requests[0]
        assert path == f"/internal/runs/{RUN_ID}/proxy-events"
        assert authorization == "Bearer evidence-token"
        assert json.loads(body) == {
            "event_type": "proxy.request.rejected",
            "attributes": {"reason": "InvalidParams"},
            "mcp_request_record_id": REQUEST_RECORD_ID,
        }
    finally:
        stop_asgi_app(running)
        forwarder.close()
        server.shutdown()
        server.server_close()


async def test_no_run_header_forwards_nothing() -> None:
    server, recorder = _start_recorder()
    forwarder = EvidenceForwarder(f"http://127.0.0.1:{server.server_port}", "evidence-token")
    running = start_asgi_app(
        build_proxy_app("http://127.0.0.1:9/mcp", evidence_forwarder=forwarder)
    )
    try:
        async with httpx2.AsyncClient(timeout=5.0) as client:
            response = await client.post(
                f"{running.base_url}/mcp", json=_malformed_params_request()
            )
        assert response.status_code == 200, response.text
        await asyncio.sleep(0.3)
        assert recorder.requests == []
    finally:
        stop_asgi_app(running)
        forwarder.close()
        server.shutdown()
        server.server_close()
