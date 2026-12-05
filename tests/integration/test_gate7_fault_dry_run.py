"""FR-029 / ASL-0301: deterministic fault-plan dry-run integration tests."""

from __future__ import annotations

from typing import Any

import httpx2
import pytest

from services.faults.compiler import SUPPORTED_PRODUCT_FAULTS
from services.faults.scheduler import DeterministicScheduler

pytestmark = pytest.mark.integration

TOKEN = "test-control-token"
SEED = 7102026

PLAN: list[dict[str, Any]] = [
    {
        "id": "FC-DRY-DROP",
        "layer": "proxy",
        "type": "drop_before_forward",
        "trigger": "proxy.request.received",
        "at_ms": 0,
    },
    {
        "id": "FC-DRY-LATE",
        "layer": "payment_simulator",
        "type": "detach_and_delay_commit",
        "trigger": "server.downstream.accepted",
        "delay_ms": 250,
    },
    {
        "id": "FC-DRY-UNMATCHED",
        "layer": "read_model",
        "type": "delay_visibility",
        "trigger": "read_model.effect.visible",
        "at_ms": 10,
    },
]


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {TOKEN}"}


def _fault(fault_id: str = "FC-BAD-1") -> dict[str, Any]:
    return {
        "id": fault_id,
        "layer": "proxy",
        "type": "drop_before_forward",
        "trigger": "proxy.request.received",
    }


async def test_dry_run_is_deterministic_and_reports_expected_fires(api_factory: Any) -> None:
    api_url = api_factory()
    body = {"fault_plan": PLAN, "seed": SEED}
    async with httpx2.AsyncClient(base_url=api_url, timeout=10.0) as client:
        runs_before = await client.get("/api/v1/runs", headers=_headers())
        assert runs_before.status_code == 200
        first = await client.post("/api/v1/fault-plans/dry-run", headers=_headers(), json=body)
        second = await client.post("/api/v1/fault-plans/dry-run", headers=_headers(), json=body)
        runs_after = await client.get("/api/v1/runs", headers=_headers())
        assert runs_after.status_code == 200

    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert first.json() == second.json()
    payload = first.json()

    assert payload["seed"] == SEED
    assert payload["fingerprint"] == DeterministicScheduler(PLAN, seed=SEED).fingerprint()
    assert len(payload["fingerprint"]) == 64
    assert payload["fired"] == ["FC-DRY-DROP", "FC-DRY-LATE"]
    assert payload["unmatched"] == ["FC-DRY-UNMATCHED"]
    # The preview must not imply that this mixed proxy+worker plan is runnable.
    assert payload["executable"] is False
    assert any("cannot be combined" in reason for reason in payload["reasons"])

    events = {item["event"]: item["faults"] for item in payload["events"]}
    assert events["proxy.request.received"] == [
        {"id": "FC-DRY-DROP", "type": "drop_before_forward", "at_ms": 0, "delay_ms": 0}
    ]
    assert events["server.downstream.accepted"] == [
        {"id": "FC-DRY-LATE", "type": "detach_and_delay_commit", "at_ms": 0, "delay_ms": 250}
    ]
    assert events["run.finalized"] == []

    # A dry run must not create a run record; no target or scenario is involved.
    assert {row["run_id"] for row in runs_after.json()} == {
        row["run_id"] for row in runs_before.json()
    }


async def test_dry_run_honours_explicit_events_and_max_fires(api_factory: Any) -> None:
    plan = [
        {
            "id": "FC-DRY-ONCE",
            "layer": "proxy",
            "type": "drop_before_forward",
            "trigger": "custom.fixture.repeat",
        },
        {
            "id": "FC-DRY-TWICE",
            "layer": "proxy",
            "type": "drop_before_forward",
            "trigger": "custom.fixture.repeat",
            "max_fires": 2,
        },
    ]
    body = {
        "fault_plan": plan,
        "seed": 7,
        "events": ["custom.fixture.repeat", "custom.fixture.repeat", "run.finalized"],
    }
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=10.0) as client:
        response = await client.post("/api/v1/fault-plans/dry-run", headers=_headers(), json=body)

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["seed"] == 7
    assert payload["executable"] is False
    twice = next(row for row in payload["support"] if row["id"] == "FC-DRY-TWICE")
    assert twice["executable"] is False
    assert any("max_fires=1" in reason for reason in twice["reasons"])
    assert payload["fired"] == ["FC-DRY-ONCE", "FC-DRY-TWICE"]
    assert payload["unmatched"] == []
    assert [item["event"] for item in payload["events"]] == [
        "custom.fixture.repeat",
        "custom.fixture.repeat",
        "run.finalized",
    ]
    assert [fault["id"] for fault in payload["events"][0]["faults"]] == [
        "FC-DRY-ONCE",
        "FC-DRY-TWICE",
    ]
    assert [fault["id"] for fault in payload["events"][1]["faults"]] == ["FC-DRY-TWICE"]
    assert payload["events"][2]["faults"] == []


@pytest.mark.parametrize(
    "plan",
    [
        [{"id": "FC-BAD-1", "layer": "proxy", "type": "drop_before_forward"}],
        [_fault("F-001")],
        [_fault(), _fault()],
        [{**_fault(), "max_fires": 0}],
        [{**_fault(), "unexpected": True}],
        [{**_fault(), "type": "not_a_fault_type"}],
        [{**_fault(), "layer": "database"}],
        [{**_fault(), "at_ms": -1}],
    ],
    ids=[
        "missing-trigger",
        "bare-fault-id",
        "duplicate-id",
        "max-fires-zero",
        "unknown-field",
        "unknown-type",
        "unknown-layer",
        "negative-at-ms",
    ],
)
async def test_invalid_fault_plan_returns_422(api_factory: Any, plan: list[dict[str, Any]]) -> None:
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=10.0) as client:
        response = await client.post(
            "/api/v1/fault-plans/dry-run",
            headers=_headers(),
            json={"fault_plan": plan, "seed": SEED},
        )

    assert response.status_code == 422, response.text
    error = response.json()
    assert set(error) == {"code", "message"}
    assert error["code"] == "422"
    assert error["message"]


async def test_duplicate_fault_id_is_422_not_500(api_factory: Any) -> None:
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=10.0) as client:
        response = await client.post(
            "/api/v1/fault-plans/dry-run",
            headers=_headers(),
            json={"fault_plan": [_fault(), _fault()], "seed": SEED},
        )

    assert response.status_code == 422, response.text
    assert "duplicate fault id" in response.json()["message"]


async def test_dry_run_reports_schema_only_fault_as_non_executable(api_factory: Any) -> None:
    plan = [
        {
            "id": "SC-F-005-LEGACY",
            "layer": "client",
            "type": "legacy_cancel_notification",
            "trigger": "server.downstream.accepted",
        }
    ]
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=10.0) as client:
        response = await client.post(
            "/api/v1/fault-plans/dry-run",
            headers=_headers(),
            json={"fault_plan": plan, "seed": SEED},
        )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["executable"] is False
    assert any("legacy_cancel_notification" in reason for reason in payload["reasons"])
    row = next(item for item in payload["support"] if item["id"] == "SC-F-005-LEGACY")
    assert row["executable"] is False
    assert row["route"] is None


async def test_dry_run_reports_close_client_sse_as_executable(api_factory: Any) -> None:
    plan = [
        {
            "id": "SC-F-005",
            "layer": "test_driver",
            "type": "close_client_sse",
            "trigger": "server.downstream.accepted",
            "at_ms": 100,
        }
    ]
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=10.0) as client:
        response = await client.post(
            "/api/v1/fault-plans/dry-run",
            headers=_headers(),
            json={"fault_plan": plan, "seed": SEED},
        )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["executable"] is True, payload["reasons"]
    row = next(item for item in payload["support"] if item["id"] == "SC-F-005")
    assert row["executable"] is True
    assert row["route"] == "worker"
    assert row["required_layer"] == "test_driver"


async def test_support_matrix_matches_the_executable_subset(api_factory: Any) -> None:
    api_url = api_factory()
    async with httpx2.AsyncClient(base_url=api_url, timeout=10.0) as client:
        response = await client.get("/api/v1/fault-plans/support", headers=_headers())

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["version"] == 1
    assert len(payload["faults"]) == 19
    assert set(payload["executable"]) == set(SUPPORTED_PRODUCT_FAULTS)
    assert "legacy_cancel_notification" in payload["schema_only"]
    close_row = next(row for row in payload["faults"] if row["type"] == "close_client_sse")
    assert close_row["executable"] is True
    assert close_row["route"] == "worker"
    assert close_row["required_layer"] == "test_driver"
    proxy = next(row for row in payload["faults"] if row["type"] == "drop_before_forward")
    assert proxy["route"] == "proxy"
    assert proxy["required_layer"] == "proxy"
