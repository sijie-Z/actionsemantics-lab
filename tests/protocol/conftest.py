"""Protocol fixtures: an MCP fixture server running under uvicorn in a thread.

Each server binds a free loopback port, waits (bounded) for uvicorn's lifespan
startup, and is shut down with a bounded join. No infinite waits.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import ExitStack
from dataclasses import dataclass

import pytest

from services.mcp_fixture import FixtureState, build_server, make_app
from tests.protocol.uvicorn_runner import RunningAsgiApp, start_asgi_app, stop_asgi_app

STARTUP_TIMEOUT_SECONDS = 15.0


@dataclass
class RunningServer:
    """A uvicorn server running the MCP fixture app in a background thread."""

    url: str
    state: FixtureState
    running: RunningAsgiApp


def start_fixture_server(
    *,
    json_response: bool = False,
    stateless_http: bool = False,
    startup_timeout: float = STARTUP_TIMEOUT_SECONDS,
) -> RunningServer:
    """Start the fixture server on a free loopback port and wait for startup."""
    server, state = build_server(
        json_response=json_response,
        stateless_http=stateless_http,
    )
    app = make_app(server)
    running = start_asgi_app(app, startup_timeout=startup_timeout)
    return RunningServer(
        url=f"{running.base_url}/mcp",
        state=state,
        running=running,
    )


def stop_fixture_server(running: RunningServer) -> None:
    """Request shutdown and wait (bounded) for the uvicorn thread to exit."""
    stop_asgi_app(running.running)


@pytest.fixture(scope="module")
def shared_fixture_server() -> Iterator[tuple[str, FixtureState]]:
    """One fixture server shared by the modern and legacy smoke tests."""
    running = start_fixture_server()
    try:
        yield running.url, running.state
    finally:
        stop_fixture_server(running)


@pytest.fixture
def fixture_server_factory() -> Iterator[Callable[..., tuple[str, FixtureState]]]:
    """Start fixture servers with arbitrary transport flags; stop them at teardown."""
    with ExitStack() as stack:

        def start(
            *,
            json_response: bool = False,
            stateless_http: bool = False,
        ) -> tuple[str, FixtureState]:
            running = start_fixture_server(
                json_response=json_response,
                stateless_http=stateless_http,
            )
            stack.callback(stop_fixture_server, running)
            return running.url, running.state

        yield start
