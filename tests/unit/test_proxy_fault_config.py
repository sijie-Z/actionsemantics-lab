"""Unit tests for the standalone proxy's run fault-config client."""

from __future__ import annotations

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, ClassVar

import pytest

from services.proxy.evidence import ProxyFaultConfig

RUN_ID = "66666666-6666-4666-8666-666666666666"
FAULT = {
    "id": "FC-RUN-DROP",
    "layer": "proxy",
    "type": "drop_before_forward",
    "trigger": "proxy.request.received",
    "params": {"method": "tools/call"},
}


class _ConfigServer(BaseHTTPRequestHandler):
    requests: ClassVar[list[str]] = []
    status: ClassVar[int] = 200
    body: ClassVar[bytes] = json.dumps({"fault": FAULT}).encode()

    def do_GET(self) -> None:
        self.requests.append(self.path)
        self.send_response(self.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(self.body)))
        self.end_headers()
        self.wfile.write(self.body)

    def log_message(self, *_args: Any) -> None:
        return


@pytest.fixture()
def server() -> Any:
    _ConfigServer.requests = []
    _ConfigServer.status = 200
    _ConfigServer.body = json.dumps({"fault": FAULT}).encode()
    httpd = HTTPServer(("127.0.0.1", 0), _ConfigServer)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd, _ConfigServer
    finally:
        httpd.shutdown()
        httpd.server_close()


async def test_fetches_and_caches_the_fault(server: Any) -> None:
    httpd, recorder = server
    client = ProxyFaultConfig(f"http://127.0.0.1:{httpd.server_port}", "token")
    first = await client.fault_for(RUN_ID)
    second = await client.fault_for(RUN_ID)
    assert first == FAULT
    assert second == FAULT
    assert recorder.requests == [f"/internal/runs/{RUN_ID}/proxy-config"]


async def test_refetches_after_ttl(server: Any) -> None:
    httpd, recorder = server
    client = ProxyFaultConfig(f"http://127.0.0.1:{httpd.server_port}", "token", ttl_seconds=0.01)
    await client.fault_for(RUN_ID)
    await asyncio.sleep(0.02)
    await client.fault_for(RUN_ID)
    assert len(recorder.requests) == 2


async def test_returns_none_when_the_run_has_no_fault(server: Any) -> None:
    httpd, recorder = server
    recorder.body = json.dumps({"fault": None}).encode()
    client = ProxyFaultConfig(f"http://127.0.0.1:{httpd.server_port}", "token")
    assert await client.fault_for(RUN_ID) is None


async def test_returns_none_on_http_error(server: Any) -> None:
    httpd, recorder = server
    recorder.status = 503
    client = ProxyFaultConfig(f"http://127.0.0.1:{httpd.server_port}", "token")
    assert await client.fault_for(RUN_ID) is None


async def test_returns_none_on_malformed_body(server: Any) -> None:
    httpd, recorder = server
    recorder.body = b"not-json"
    client = ProxyFaultConfig(f"http://127.0.0.1:{httpd.server_port}", "token")
    assert await client.fault_for(RUN_ID) is None
