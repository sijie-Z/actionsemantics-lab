"""FR-029 / ASL-0301: deterministic fault-plan dry-run integration tests."""

from __future__ import annotations

from typing import Any

import httpx2
import pytest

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
