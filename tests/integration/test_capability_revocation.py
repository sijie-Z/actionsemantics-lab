"""Operator emergency revocation of run-scoped component capabilities."""

from __future__ import annotations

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
_HEADERS = {"Authorization": f"Bearer {TOKEN}"}


def _capability_fixture() -> tuple[RunStore, str, dict[str, str]]:
    store = RunStore()
    run_id = store.create_fixture_run()["run_id"]
    tokens: dict[str, str] = {}
    expires_at = datetime.now(UTC) + timedelta(hours=1)
    for producer in PRODUCERS:
        token = f"{producer}-revoke-token-{uuid.uuid4()}"
        store.create_component_capability(
            run_id,
            producer=producer,
            token_hash=hash_component_token(token),
            expires_at=expires_at,
        )
        tokens[producer] = token
    return store, run_id, tokens


def _security_events(api_url: str, run_id: str) -> list[dict[str, Any]]:
    response = httpx2.get(f"{api_url}/api/v1/runs/{run_id}/events", headers=_HEADERS, timeout=10.0)
    assert response.status_code == 200, response.text
    return [
        event
        for event in response.json()
        if event["event_type"] == "security.component_capability.revoked"
    ]


def test_revoke_all_capabilities_appends_audit_and_rejects_ingest(
    api_factory: Any,
) -> None:
    api_url = api_factory()
    store, run_id, tokens = _capability_fixture()
    response = httpx2.post(
        f"{api_url}/api/v1/runs/{run_id}/capabilities/revoke",
        headers=_HEADERS,
        json={
            "producers": list(PRODUCERS),
            "revoked_by": "operator@test",
            "reason": "incident-42",
        },
        timeout=10.0,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert {item["producer"] for item in body["revoked"]} == set(PRODUCERS)
    assert body["already_revoked"] == []
    assert body["missing"] == []

    for producer, token in tokens.items():
        assert store.validate_component_capability(run_id, producer, token) is False

    rejected = httpx2.post(
        f"{api_url}/internal/run-events/{run_id}",
        headers={"x-asl-component-token": tokens["mcp_server"]},
        json={
            "event_type": "server.execution.accepted",
            "attributes": {"tool_name": "issue_refund"},
        },
        timeout=10.0,
    )
    assert rejected.status_code == 401, rejected.text

    events = _security_events(api_url, run_id)
    assert len(events) == 3
    assert {event["attributes"]["producer"] for event in events} == set(PRODUCERS)
    for event in events:
        assert event["attributes"]["revoked_by"] == "operator@test"
        assert event["attributes"]["reason"] == "incident-42"
        assert event["attributes"]["revoked_at"]
        serialized = str(event)
        assert "token_hash" not in serialized
        assert tokens["mcp_server"] not in serialized

    again = httpx2.post(
        f"{api_url}/api/v1/runs/{run_id}/capabilities/revoke",
        headers=_HEADERS,
        json={"producers": list(PRODUCERS)},
        timeout=10.0,
    )
    assert again.status_code == 200, again.text
    assert again.json()["revoked"] == []
    assert {item["producer"] for item in again.json()["already_revoked"]} == set(PRODUCERS)
    assert len(_security_events(api_url, run_id)) == 3


def test_revoke_one_producer_leaves_others_valid(api_factory: Any) -> None:
    api_url = api_factory()
    store, run_id, tokens = _capability_fixture()
    response = httpx2.post(
        f"{api_url}/api/v1/runs/{run_id}/capabilities/revoke",
        headers=_HEADERS,
        json={"producers": ["mcp_server"], "reason": "target compromise"},
        timeout=10.0,
    )
    assert response.status_code == 200, response.text
    assert [item["producer"] for item in response.json()["revoked"]] == ["mcp_server"]
    assert store.validate_component_capability(run_id, "mcp_server", tokens["mcp_server"]) is False
    assert (
        store.validate_component_capability(
            run_id, "payment_simulator", tokens["payment_simulator"]
        )
        is True
    )
    assert store.validate_component_capability(run_id, "oracle", tokens["oracle"]) is True
    assert len(_security_events(api_url, run_id)) == 1


def test_revoke_validates_run_producers_and_auth(api_factory: Any) -> None:
    api_url = api_factory()
    _, run_id, _ = _capability_fixture()
    unknown_run = str(uuid.uuid4())

    missing_auth = httpx2.post(
        f"{api_url}/api/v1/runs/{run_id}/capabilities/revoke",
        json={"producers": ["mcp_server"]},
        timeout=10.0,
    )
    assert missing_auth.status_code == 401

    unknown = httpx2.post(
        f"{api_url}/api/v1/runs/{unknown_run}/capabilities/revoke",
        headers=_HEADERS,
        json={"producers": ["mcp_server"]},
        timeout=10.0,
    )
    assert unknown.status_code == 404, unknown.text

    invalid = httpx2.post(
        f"{api_url}/api/v1/runs/{run_id}/capabilities/revoke",
        headers=_HEADERS,
        json={"producers": ["registry"]},
        timeout=10.0,
    )
    assert invalid.status_code == 422, invalid.text

    empty = httpx2.post(
        f"{api_url}/api/v1/runs/{run_id}/capabilities/revoke",
        headers=_HEADERS,
        json={"producers": []},
        timeout=10.0,
    )
    assert empty.status_code == 422, empty.text
