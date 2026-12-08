"""Benchmark the MCP proxy hop against NFR-011 (p95 < 50 ms).

Starts a minimal upstream ASGI app and the proxy under test on free loopback
ports, warms up, then measures sequential request latency through the proxy.
The default ``--proxy strict`` exercises the production protocol-aware proxy
with modern headers and validation; ``--proxy spike`` measures the Gate 0
transparent proxy. The result is a JSON summary with p50/p95/p99; the process
exits non-zero when p95 exceeds the threshold (disable with ``--no-gate``).
"""

from __future__ import annotations

import argparse
import json
import socket
import sys
import threading
import time
from pathlib import Path
from typing import Any, Self

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import httpx2
import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from services.proxy.app import build_proxy_app as build_strict_proxy_app
from services.proxy.benchmark import summarize
from services.proxy.spike import build_proxy_app as build_spike_proxy_app

STRICT_HEADERS = {
    "mcp-protocol-version": "2026-07-28",
    "accept": "application/json, text/event-stream",
    "mcp-method": "initialize",
}

STRICT_PAYLOAD: dict[str, Any] = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {},
}

DEFAULT_PAYLOAD: dict[str, Any] = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "tools/call",
    "params": {"name": "echo", "arguments": {"value": "benchmark"}},
}


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class RunningServer:
    """Run a uvicorn app in a daemon thread for the lifetime of a context."""

    def __init__(self, app: Any, port: int) -> None:
        config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    def __enter__(self) -> Self:
        self.thread.start()
        deadline = time.monotonic() + 10.0
        while not self.server.started:
            if time.monotonic() >= deadline:
                raise RuntimeError("server did not start within 10 s")
            time.sleep(0.02)
        return self

    def __exit__(self, *exc: object) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=5.0)


def upstream_app() -> Starlette:
    async def handle(request: Request) -> JSONResponse:
        body = await request.body()
        return JSONResponse(
            {
                "jsonrpc": "2.0",
                "id": "benchmark",
                "result": {"ok": True, "bytes": len(body)},
            }
        )

    return Starlette(routes=[Route("/mcp", handle, methods=["POST"])])


def run_benchmark(
    *,
    requests: int,
    warmup: int,
    threshold_ms: float,
    proxy: str = "strict",
) -> dict[str, Any]:
    upstream_port = free_port()
    proxy_port = free_port()
    upstream_url = f"http://127.0.0.1:{upstream_port}/mcp"
    proxy_url = f"http://127.0.0.1:{proxy_port}"
    if proxy == "strict":
        proxy_app = build_strict_proxy_app(upstream_url, protocol_profile="mcp-http-2026-07-28")
        payload = STRICT_PAYLOAD
        headers = STRICT_HEADERS
    elif proxy == "spike":
        proxy_app = build_spike_proxy_app(upstream_url)
        payload = DEFAULT_PAYLOAD
        headers = {}
    else:
        raise ValueError(f"unknown proxy mode: {proxy}")

    with (
        RunningServer(upstream_app(), upstream_port),
        RunningServer(proxy_app, proxy_port),
        httpx2.Client(base_url=proxy_url, timeout=10.0) as client,
    ):
        for _ in range(warmup):
            response = client.post("/mcp", json=payload, headers=headers)
            response.raise_for_status()
        latencies: list[float] = []
        for _ in range(requests):
            started = time.perf_counter()
            response = client.post("/mcp", json=payload, headers=headers)
            latencies.append((time.perf_counter() - started) * 1000.0)
            response.raise_for_status()
            payload_doc = response.json()
            if not payload_doc.get("result", {}).get("ok"):
                raise RuntimeError("proxy returned an unexpected payload")

    summary = summarize(latencies)
    p95 = float(summary["p95_ms"])
    return {
        **summary,
        "warmup": warmup,
        "threshold_ms": threshold_ms,
        "passed": p95 <= threshold_ms,
        "proxy": proxy,
        "proxy_url": proxy_url,
        "upstream_url": upstream_url,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Proxy p95 benchmark (NFR-011)")
    parser.add_argument("--requests", type=int, default=200)
    parser.add_argument("--warmup", type=int, default=20)
    parser.add_argument("--threshold-ms", type=float, default=50.0)
    parser.add_argument("--proxy", choices=("strict", "spike"), default="strict")
    parser.add_argument("--json-out", type=Path)
    parser.add_argument(
        "--no-gate",
        action="store_true",
        help="always exit 0 even when p95 exceeds the threshold",
    )
    args = parser.parse_args()
    if args.requests < 1 or args.warmup < 0:
        raise SystemExit("--requests must be >= 1 and --warmup >= 0")

    report = run_benchmark(
        requests=args.requests,
        warmup=args.warmup,
        threshold_ms=args.threshold_ms,
        proxy=args.proxy,
    )
    rendered = json.dumps(report, indent=2)
    print(rendered)
    if args.json_out is not None:
        args.json_out.write_text(rendered + "\n", encoding="utf-8", newline="\n")
    return 0 if report["passed"] or args.no_gate else 1


if __name__ == "__main__":
    raise SystemExit(main())
