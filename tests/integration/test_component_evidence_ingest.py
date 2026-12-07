"""Producer-scoped ingest: durability, ownership and idempotency."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx2
import pytest

from services.runtime.component_evidence import hash_component_token
from services.worker.store import RunStore

pytestmark = pytest.mark.integration

TOKEN = "test-control-token"
PRODUCERS = ("mcp_server", "payment_simulator", "oracle")


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {TOKEN}"}


def _headers_for(token: str) -> dict[str, str]:
    return {"x-asl-component-token": token}


def _fixture_with_capabilities() -> tuple[str, dict[str, str]]:
    store = RunStore()
    fixture = store.create_fixture_run()
    run_id = fixture["run_id"]
    tokens = {producer: f"{producer}-token-{uuid.uuid4()}" for producer in PRODUCERS}
    expires_at = datetime.now(UTC) + timedelta(hours=1)
    for producer, token in tokens.items():
        store.create_component_capability(
            run_id,
            producer=producer,
            token_hash=hash_component_token(token),
            expires_at=expires_at,
        )
    return run_id, tokens


async def _events(client: httpx2.AsyncClient, run_id: str) -> list[dict[str, Any]]:
    response = await client.get(f"/api/v1/runs/{run_id}/events", headers=_headers())
    assert response.status_code == 200, response.text
    return response.json()


async def test_server_event_is_idempotent_and_preserves_producer_time(
    api_factory: Any,
) -> None:
    api_url = api_factory()
    run_id, tokens = _fixture_with_capabilities()
    store = RunStore()
    action_id = store.create_logical_action(run_id)
    attempt_id = store.create_attempt(action_id, attempt_no=1)
    occurred_at = "2026-12-05T10:00:00+00:00"
    payload = {
        "event_type": "server.downstream.accepted",
        "client_event_id": "server-exec-1:downstream",
        "occurred_at": occurred_at,
        "attempt_origin": "AGENT",
        "attempt_id": attempt_id,
        "logical_action_id": action_id,
        "link_method": "EXPLICIT",
        "confidence": "HIGH",
        "attributes": {"result_status": "COMMITTED"},
    }
    async with httpx2.AsyncClient(base_url=api_url, timeout=10.0) as client:
        first = await client.post(
            f"/internal/run-events/{run_id}",
            headers=_headers_for(tokens["mcp_server"]),
            json=payload,
        )
        second = await client.post(
            f"/internal/run-events/{run_id}",
            headers=_headers_for(tokens["mcp_server"]),
            json=payload,
        )
        events = await _events(client, run_id)

    assert first.status_code == 200, first.text
    assert first.json()["accepted"] is True
    assert first.json()["duplicate"] is False
    assert second.status_code == 200, second.text
    assert second.json()["duplicate"] is True
    assert second.json()["event_id"] == first.json()["event_id"]

    matches = [event for event in events if event["event_type"] == "server.downstream.accepted"]
    assert len(matches) == 1
    event = matches[0]
    assert event["source_component"] == "mcp_server"
    assert event["attempt_id"] == attempt_id
    assert event["logical_action_id"] == action_id
    assert event["attributes"]["provenance"] == "component_reported"
    parsed_occurred = datetime.fromisoformat(event["occurred_at"])
    assert parsed_occurred == datetime.fromisoformat(occurred_at)


async def test_foreign_linkage_is_recorded_but_not_applied(api_factory: Any) -> None:
    """A producer cannot attach its run's evidence to another run's attempt."""
    api_url = api_factory()
    run_id, tokens = _fixture_with_capabilities()
    foreign_attempt_id = str(uuid.uuid4())
    foreign_action_id = f"la-{uuid.uuid4()}"
    async with httpx2.AsyncClient(base_url=api_url, timeout=10.0) as client:
        appended = await client.post(
            f"/internal/run-events/{run_id}",
            headers=_headers_for(tokens["mcp_server"]),
            json={
                "event_type": "server.downstream.accepted",
                "client_event_id": "server-exec-foreign-link",
                "attempt_id": foreign_attempt_id,
                "logical_action_id": foreign_action_id,
                "attributes": {"result_status": "COMMITTED"},
            },
        )
        events = await _events(client, run_id)

    assert appended.status_code == 200, appended.text
    event = next(
        item
        for item in events
        if item["event_type"] == "server.downstream.accepted"
        and item["attributes"].get("result_status") == "COMMITTED"
    )
    assert event["attempt_id"] is None
    assert event["logical_action_id"] is None
    assert event["attributes"]["unlinked_attempt_id"] == foreign_attempt_id
    assert event["attributes"]["unlinked_logical_action_id"] == foreign_action_id


async def test_concurrent_duplicate_client_event_is_idempotent(api_factory: Any) -> None:
    """The UniqueViolation race path returns one event, not two."""
    api_url = api_factory()
    run_id, tokens = _fixture_with_capabilities()
    payload = {
        "event_type": "server.downstream.accepted",
        "client_event_id": "server-exec-concurrent-duplicate",
        "attributes": {"result_status": "COMMITTED"},
    }
    async with httpx2.AsyncClient(base_url=api_url, timeout=10.0) as client:
        responses = await asyncio.gather(
            *[
                client.post(
                    f"/internal/run-events/{run_id}",
                    headers=_headers_for(tokens["mcp_server"]),
                    json=payload,
                )
                for _ in range(2)
            ]
        )
        events = await _events(client, run_id)

    assert all(response.status_code == 200 for response in responses)
    assert sum(response.json()["duplicate"] is False for response in responses) == 1
    assert sum(response.json()["duplicate"] is True for response in responses) == 1
    matches = [event for event in events if event["event_type"] == "server.downstream.accepted"]
    assert len(matches) == 1


async def test_expired_or_finalized_capability_is_rejected(
    api_factory: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    api_url = api_factory()
    run_id, tokens = _fixture_with_capabilities()
    store = RunStore()
    store.create_component_capability(
        run_id,
        producer="mcp_server",
        token_hash=hash_component_token(tokens["mcp_server"]),
        expires_at=datetime.now(UTC) - timedelta(seconds=1),
    )
    payload = {
        "event_type": "server.downstream.accepted",
        "client_event_id": "expired-capability",
        "attributes": {},
    }
    async with httpx2.AsyncClient(base_url=api_url, timeout=10.0) as client:
        expired = await client.post(
            f"/internal/run-events/{run_id}",
            headers=_headers_for(tokens["mcp_server"]),
            json=payload,
        )

        store.create_component_capability(
            run_id,
            producer="mcp_server",
            token_hash=hash_component_token(tokens["mcp_server"]),
            expires_at=datetime.now(UTC) + timedelta(hours=1),
        )
        store.finalize_run(run_id, state="ERROR", result="ERROR")
        monkeypatch.setenv("ASL_MCP_CAPABILITY_TERMINAL_GRACE_SECONDS", "0")
        finalized = await client.post(
            f"/internal/run-events/{run_id}",
            headers=_headers_for(tokens["mcp_server"]),
            json={**payload, "client_event_id": "finalized-capability"},
        )
        oracle_still_allowed = await client.post(
            f"/internal/run-events/{run_id}",
            headers=_headers_for(tokens["oracle"]),
            json={
                "event_type": "oracle.snapshot.completed",
                "client_event_id": "oracle-after-finalize",
                "attributes": {"outcome": "UNKNOWN"},
            },
        )

    assert expired.status_code == 401
    assert finalized.status_code == 401
    assert oracle_still_allowed.status_code == 200


async def test_producer_capability_cannot_append_another_producers_event(
    api_factory: Any,
) -> None:
    api_url = api_factory()
    run_id, tokens = _fixture_with_capabilities()
    async with httpx2.AsyncClient(base_url=api_url, timeout=10.0) as client:
        provider_with_server_token = await client.post(
            f"/internal/run-events/{run_id}",
            headers=_headers_for(tokens["mcp_server"]),
            json={"event_type": "provider.effect.committed", "attributes": {}},
        )
        server_with_payment_token = await client.post(
            f"/internal/run-events/{run_id}",
            headers=_headers_for(tokens["payment_simulator"]),
            json={"event_type": "server.execution.accepted", "attributes": {}},
        )
        oracle_event = await client.post(
            f"/internal/run-events/{run_id}",
            headers=_headers_for(tokens["oracle"]),
            json={
                "event_type": "oracle.snapshot.completed",
                "client_event_id": "oracle-snapshot-1",
                "attributes": {"outcome": "COMMITTED"},
            },
        )
        events = await _events(client, run_id)

    assert provider_with_server_token.status_code == 401
    assert server_with_payment_token.status_code == 401
    assert oracle_event.status_code == 200, oracle_event.text
    created = [event for event in events if event["event_type"] == "oracle.snapshot.completed"]
    assert len(created) == 1
    assert created[0]["source_component"] == "oracle"


async def test_ingest_rejects_invalid_payloads_without_leaking_supported_types(
    api_factory: Any,
) -> None:
    api_url = api_factory()
    run_id, tokens = _fixture_with_capabilities()
    async with httpx2.AsyncClient(base_url=api_url, timeout=10.0) as client:
        missing_token = await client.post(
            f"/internal/run-events/{run_id}",
            json={"event_type": "server.downstream.accepted"},
        )
        unsupported = await client.post(
            f"/internal/run-events/{run_id}",
            headers=_headers_for(tokens["mcp_server"]),
            json={"event_type": "totally.unknown", "attributes": {}},
        )
        no_timezone = await client.post(
            f"/internal/run-events/{run_id}",
            headers=_headers_for(tokens["mcp_server"]),
            json={
                "event_type": "server.downstream.accepted",
                "occurred_at": "2026-12-05T10:00:00",
                "attributes": {},
            },
        )
        invalid_run = await client.post(
            "/internal/run-events/not-a-uuid",
            headers=_headers_for(tokens["mcp_server"]),
            json={"event_type": "server.downstream.accepted", "attributes": {}},
        )

    assert missing_token.status_code == 401
    assert unsupported.status_code == 422
    assert no_timezone.status_code == 422
    assert invalid_run.status_code == 422
