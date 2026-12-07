"""Run an ASGI app under uvicorn in a background thread with bounded waits."""

from __future__ import annotations

import socket
import threading
import time
from dataclasses import dataclass

import uvicorn
from starlette.types import ASGIApp

STARTUP_TIMEOUT_SECONDS = 15.0
SHUTDOWN_TIMEOUT_SECONDS = 5.0


@dataclass
class RunningAsgiApp:
    """A uvicorn server running an ASGI app in a daemon thread."""

    base_url: str
    server: uvicorn.Server
    thread: threading.Thread
    port: int


def _free_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def start_asgi_app(
    app: ASGIApp,
    *,
    startup_timeout: float = STARTUP_TIMEOUT_SECONDS,
    access_log: bool = False,
) -> RunningAsgiApp:
    """Start ``app`` on a free loopback port and wait for lifespan startup."""
    port = _free_loopback_port()
    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=port,
        log_level="info" if access_log else "warning",
        access_log=access_log,
        timeout_graceful_shutdown=2,
    )
    uvicorn_server = uvicorn.Server(config)
    thread = threading.Thread(
        target=uvicorn_server.run,
        name=f"asl-g0-asgi-{port}",
        daemon=True,
    )
    thread.start()

    deadline = time.monotonic() + startup_timeout
    while not uvicorn_server.started:
        if not thread.is_alive():
            raise RuntimeError("uvicorn thread exited before startup completed")
        if time.monotonic() >= deadline:
            uvicorn_server.should_exit = True
            thread.join(timeout=SHUTDOWN_TIMEOUT_SECONDS)
            raise TimeoutError(f"uvicorn app did not start within {startup_timeout}s")
        time.sleep(0.01)

    return RunningAsgiApp(
        base_url=f"http://127.0.0.1:{port}",
        server=uvicorn_server,
        thread=thread,
        port=port,
    )


def stop_asgi_app(running: RunningAsgiApp) -> None:
    """Request shutdown and wait (bounded) for the uvicorn thread to exit."""
    running.server.should_exit = True
    running.thread.join(timeout=SHUTDOWN_TIMEOUT_SECONDS)
    if running.thread.is_alive():
        raise RuntimeError(
            f"uvicorn app on port {running.port} did not stop within {SHUTDOWN_TIMEOUT_SECONDS}s"
        )
