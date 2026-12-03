"""Gate 0 MCP fixture server.

A tiny in-memory MCP server used only to observe SDK v2.3.0 protocol behaviour.
It intentionally has no business logic, database, or external calls.
"""

from __future__ import annotations

import asyncio
from typing import TypedDict

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from starlette.applications import Starlette


class FixtureState(TypedDict):
    """Observable server-side state for the Gate 0 cancellation probes."""

    progress: int
    finished: bool
    cancelled: bool


def build_server(
    json_response: bool = False,
    stateless_http: bool = False,
) -> tuple[MCPServer, FixtureState]:
    """Build the fixture server plus its shared observation state.

    The transport flags are remembered on the server object so ``make_app`` can
    default to the same configuration that the fixture was built with.
    """
    state: FixtureState = {"progress": 0, "finished": False, "cancelled": False}
    server = MCPServer(name="asl-gate0-fixture", version="0.0.0")

    @server.tool()
    async def echo(value: str) -> str:
        """Return the supplied value unchanged."""
        return value

    @server.tool()
    async def slow_refund(ctx: Context) -> str:
        """Report progress once, then sleep long enough to be cancelled."""
        await ctx.report_progress(1, 10, "accepted")
        state["progress"] = 1
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            state["cancelled"] = True
            raise
        state["finished"] = True
        return "refund_finished"

    # Transport flags are transport-level configuration, applied in make_app().
    server.asl_json_response = json_response  # type: ignore[attr-defined]
    server.asl_stateless_http = stateless_http  # type: ignore[attr-defined]
    return server, state


def make_app(
    server: MCPServer,
    *,
    json_response: bool | None = None,
    stateless_http: bool | None = None,
) -> Starlette:
    """Create the Streamable HTTP Starlette app for the fixture server."""
    resolved_json_response = (
        bool(getattr(server, "asl_json_response", False))
        if json_response is None
        else json_response
    )
    resolved_stateless_http = (
        bool(getattr(server, "asl_stateless_http", False))
        if stateless_http is None
        else stateless_http
    )
    return server.streamable_http_app(
        json_response=resolved_json_response,
        stateless_http=resolved_stateless_http,
    )
