"""Gate 7 target discovery metadata and explicit probe tests."""

from __future__ import annotations

import re
import uuid
from typing import Any

import httpx2
import pytest

pytestmark = pytest.mark.integration

TOKEN = "test-control-token"


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {TOKEN}"}


async def _create_project(client: httpx2.AsyncClient) -> str:
    project = await client.post(
        "/api/v1/projects",
        headers=_headers(),
        json={"name": f"gate7-{uuid.uuid4().hex[:8]}"},
    )
    assert project.status_code == 201, project.text
    return str(project.json()["id"])


async def _create_target(
    client: httpx2.AsyncClient,
    project_id: str,
    endpoint: str,
    *,
    name: str = "gate7-refund",
) -> dict[str, Any]:
    target = await client.post(
        "/api/v1/targets",
        headers=_headers(),
        json={
            "project_id": project_id,
            "name": name,
            "endpoint": endpoint,
            "protocol_profile": "mcp-http-2026-07-28",
        },
    )
    assert target.status_code == 201, target.text
    return dict(target.json())


async def _find_target(
    client: httpx2.AsyncClient, project_id: str, target_id: str
) -> dict[str, Any]:
    listed = await client.get(
        "/api/v1/targets", headers=_headers(), params={"project_id": project_id}
    )
    assert listed.status_code == 200, listed.text
    return next(item for item in listed.json() if item["id"] == target_id)


async def test_probe_persists_discovery_metadata(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=20.0) as client:
        project_id = await _create_project(client)
        created = await _create_target(client, project_id, gate1_services["mcp_url"])
        target_id = created["id"]
        assert created["probe_count"] == 0
        assert created["last_seen_at"] is None
        assert created["last_probe_error"] is None
        assert created["server_name"] is None
        assert created["capabilities"] == {}

        probed = await client.post(f"/api/v1/targets/{target_id}/probe", headers=_headers())
        assert probed.status_code == 200, probed.text
        metadata = probed.json()
        assert metadata["id"] == target_id
        assert metadata["server_name"] == "asl-refund-reference"
        assert metadata["server_version"] == "0.2.0"
        assert metadata["protocol_version"] == "2026-07-28"
        assert isinstance(metadata["capabilities"], dict)
        assert "tools" in metadata["capabilities"]
        assert metadata["instructions"] is None
        assert metadata["last_seen_at"] is not None
        assert metadata["last_probe_error"] is None
        assert metadata["probe_count"] == 1

        listed = await _find_target(client, project_id, target_id)
        assert listed["server_name"] == metadata["server_name"]
        assert listed["server_version"] == metadata["server_version"]
        assert listed["protocol_version"] == metadata["protocol_version"]
        assert listed["capabilities"] == metadata["capabilities"]
        assert listed["last_seen_at"] == metadata["last_seen_at"]
        assert listed["probe_count"] == 1

        again = await client.post(f"/api/v1/targets/{target_id}/probe", headers=_headers())
        assert again.status_code == 200, again.text
        assert again.json()["probe_count"] == 2
        assert again.json()["last_probe_error"] is None


async def test_probe_failure_is_redacted_and_persisted(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=20.0) as client:
        project_id = await _create_project(client)
        created = await _create_target(
            client,
            project_id,
            "http://127.0.0.1:1/mcp",
            name="gate7-unreachable",
        )
        target_id = created["id"]

        failed = await client.post(f"/api/v1/targets/{target_id}/probe", headers=_headers())
        assert failed.status_code == 502, failed.text
        payload = failed.json()
        assert payload["code"] == "502"
        assert isinstance(payload["message"], str)
        for secret in (TOKEN, "local-control-only-change-me", "http://127.0.0.1:1"):
            assert secret not in failed.text

        listed = await _find_target(client, project_id, target_id)
        assert listed["last_probe_error"]
        assert re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", listed["last_probe_error"])
        assert listed["probe_count"] == 1
        assert listed["last_seen_at"] is None
        assert listed["server_name"] is None
        assert listed["capabilities"] == {}


async def test_probe_is_read_only_in_public_demo(
    api_factory: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ASL_PUBLIC_DEMO", "true")
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=10.0) as client:
        response = await client.post(f"/api/v1/targets/{uuid.uuid4()}/probe", headers=_headers())
        assert response.status_code == 403
        assert response.json()["code"] == "403"
