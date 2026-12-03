"""SDK smoke tests: one server, modern and legacy client paths."""

from __future__ import annotations

import pytest
from mcp.client import Client

pytestmark = pytest.mark.protocol


def _result_text(result: object) -> str:
    content = getattr(result, "content", [])
    return "".join(getattr(item, "text", "") for item in content)


async def _assert_echo_roundtrip(client: Client) -> None:
    tools = await client.list_tools()
    names = {tool.name for tool in tools.tools}
    assert "echo" in names

    result = await client.call_tool("echo", {"value": "hi"})
    assert "hi" in _result_text(result)


async def test_modern_auto_negotiates_2026_07_28(
    shared_fixture_server: tuple[str, object],
) -> None:
    url, _state = shared_fixture_server
    async with Client(url, mode="auto") as client:
        assert client.protocol_version == "2026-07-28"
        await _assert_echo_roundtrip(client)


async def test_legacy_negotiates_2025_11_25(
    shared_fixture_server: tuple[str, object],
) -> None:
    url, _state = shared_fixture_server
    async with Client(url, mode="legacy") as client:
        assert client.protocol_version == "2025-11-25"
        await _assert_echo_roundtrip(client)
