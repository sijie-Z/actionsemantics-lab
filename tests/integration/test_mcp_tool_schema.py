"""The reference target's business schema carries no harness identity fields."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from mcp.client import Client

pytestmark = pytest.mark.integration


def _input_schema(tool: Any) -> dict[str, Any]:
    schema = getattr(tool, "inputSchema", None)
    if schema is None:
        schema = getattr(tool, "input_schema", None)
    return schema if isinstance(schema, dict) else {}


def test_reference_tools_expose_only_business_arguments(
    gate1_services: dict[str, Any],
) -> None:
    async def exercise() -> None:
        async with Client(gate1_services["mcp_url"], mode="auto") as client:
            listed = await client.list_tools()
            by_name = {tool.name: tool for tool in listed.tools}
            for name in ("issue_refund", "get_refund_status", "get_refund_summary"):
                properties = set(_input_schema(by_name[name]).get("properties", {}))
                assert properties, name
                assert not {item for item in properties if item.startswith("asl_")}, (
                    name,
                    properties,
                )

    asyncio.run(exercise())


def test_business_only_call_succeeds_without_identity_metadata(
    gate1_services: dict[str, Any],
) -> None:
    async def exercise() -> None:
        async with Client(gate1_services["mcp_url"], mode="auto") as client:
            result = await client.call_tool(
                "issue_refund",
                {
                    "refund_case_id": "CASE-G1-001",
                    "order_id": "ORDER-G1-001",
                    "provider_payment_id": "PAY-G1-001",
                    "amount_minor": 5000,
                    "currency": "USD",
                    "idempotency_key": "strict-schema-call",
                },
            )
        payload = result.structured_content
        assert isinstance(payload, dict)
        assert payload.get("status") in {"COMMITTED", "ACCEPTED"}

    asyncio.run(exercise())
