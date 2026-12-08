"""Provider-originated evidence: outbox, recovery, cancellation and retry."""

from __future__ import annotations

import asyncio
import os
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx2
import psycopg
import pytest

from services.payment_simulator.app import (
    _enqueue_evidence,
    _flush_evidence_outbox,
    _recover_due_jobs,
    _refresh_read_model,
)
from services.runtime.component_evidence import hash_component_token
from services.worker.store import RunStore

pytestmark = pytest.mark.integration

TOKEN = "test-control-token"
PRODUCERS = ("mcp_server", "payment_simulator", "oracle")


def _payment_dsn() -> str:
    url = os.environ.get("PAYMENT_DATABASE_URL")
    if url:
        return url.replace("postgresql+psycopg://", "postgresql://")
    host = os.environ.get("ASL_PG_HOST", "127.0.0.1")
    port = os.environ.get("ASL_PG_PORT", "55432")
    return (
        f"postgresql://asl_payment_login:local-payment-only-change-me@{host}:{port}/actionsemantics"
    )


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {TOKEN}"}


def _internal_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {os.environ.get('ASL_PAYMENT_INTERNAL_TOKEN', '')}"}


def _capability_fixture() -> tuple[str, str]:
    store = RunStore()
    fixture = store.create_fixture_run()
    run_id = fixture["run_id"]
    payment_token = f"payment-token-{uuid.uuid4()}"
    expires_at = datetime.now(UTC) + timedelta(hours=1)
    for producer in PRODUCERS:
        token = (
            payment_token if producer == "payment_simulator" else f"{producer}-token-{uuid.uuid4()}"
        )
        store.create_component_capability(
            run_id,
            producer=producer,
            token_hash=hash_component_token(token),
            expires_at=expires_at,
        )
    return run_id, payment_token


def _register_channel(
    payment_url: str,
    run_id: str,
    *,
    api_url: str,
    token: str,
) -> None:
    headers = _internal_headers()
    internal_token = os.environ.get("ASL_PAYMENT_EVIDENCE_TOKEN", "").strip()
    if internal_token:
        headers["x-asl-internal-token"] = internal_token
    response = httpx2.put(
        f"{payment_url}/internal/runs/{run_id}/evidence",
        headers=headers,
        json={"evidence_url": f"{api_url}/internal/run-events/{run_id}", "token": token},
        timeout=10.0,
    )
    assert response.status_code == 200, response.text


def _outbox_rows(run_id: str) -> list[dict[str, Any]]:
    with psycopg.connect(_payment_dsn()) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT event_type, client_event_id, delivered_at, attempts "
            "FROM provider.evidence_outbox WHERE run_id = %s ORDER BY id",
            (run_id,),
        )
        rows = cur.fetchall()
    return [
        {
            "event_type": row[0],
            "client_event_id": row[1],
            "delivered": row[2] is not None,
            "attempts": row[3],
        }
        for row in rows
    ]


def _flush_until_drained(run_id: str, *, attempts: int = 10) -> None:
    """Retry the outbox sweep a bounded number of times.

    Delivery is at-least-once and each attempt has a one-second timeout, so a
    busy host can leave rows pending after a single sweep. The product retries
    on the next sweep; tests do the same instead of assuming one pass.
    """
    for _ in range(attempts):
        _flush_evidence_outbox()
        rows = _outbox_rows(run_id)
        if rows and all(row["delivered"] for row in rows):
            return
        time.sleep(0.2)


def _flush_until_delivered(
    run_id: str, event_type: str, *, attempts: int = 10
) -> list[dict[str, Any]]:
    rows = _outbox_rows(run_id)
    for _ in range(attempts):
        _flush_evidence_outbox()
        rows = _outbox_rows(run_id)
        if any(row["event_type"] == event_type and row["delivered"] for row in rows):
            return rows
        time.sleep(0.2)
    return rows


def _refund_body(run_id: str, *, key: str, detached: bool = False) -> dict[str, Any]:
    return {
        "refund_case_id": "CASE-G1-001",
        "order_id": "ORDER-G1-001",
        "provider_payment_id": "PAY-G1-001",
        "amount_minor": 5000,
        "currency": "USD",
        "idempotency_key": key,
        "run_id": run_id,
        "commit_mode": "detached" if detached else "inline",
        "commit_delay_ms": 30000 if detached else 0,
    }


async def _wait_for_events(
    client: httpx2.AsyncClient, run_id: str, event_types: set[str]
) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for _ in range(50):
        response = await client.get(f"/api/v1/runs/{run_id}/events", headers=_headers())
        assert response.status_code == 200, response.text
        events = response.json()
        if event_types.issubset({event["event_type"] for event in events}):
            return events
        await asyncio.sleep(0.1)
    return events


def test_channel_registration_requires_internal_token_and_ingest_path(
    api_factory: Any, gate1_services: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A local caller cannot redirect provider evidence or exfiltrate its token."""
    api_url = api_factory()
    run_id, payment_token = _capability_fixture()
    endpoint = f"{gate1_services['payment_url']}/internal/runs/{run_id}/evidence"
    payload = {
        "evidence_url": f"{api_url}/internal/run-events/{run_id}",
        "token": payment_token,
    }
    missing = httpx2.put(endpoint, json=payload, timeout=10.0)
    assert missing.status_code == 401

    wrong_bearer = httpx2.put(
        endpoint,
        headers={"Authorization": "Bearer not-the-internal-token"},
        json=payload,
        timeout=10.0,
    )
    assert wrong_bearer.status_code == 401

    monkeypatch.delenv("ASL_PAYMENT_EVIDENCE_TOKEN", raising=False)
    unconfigured = httpx2.put(endpoint, headers=_internal_headers(), json=payload, timeout=10.0)
    assert unconfigured.status_code == 503
    monkeypatch.setenv("ASL_PAYMENT_EVIDENCE_TOKEN", "test-payment-evidence-token")

    internal_token = os.environ["ASL_PAYMENT_EVIDENCE_TOKEN"]
    wrong_path = httpx2.put(
        endpoint,
        headers={**_internal_headers(), "x-asl-internal-token": internal_token},
        json={
            "evidence_url": f"{api_url}/internal/not-the-ingest-route/{run_id}",
            "token": payment_token,
        },
        timeout=10.0,
    )
    assert wrong_path.status_code == 422

    wrong_run = httpx2.put(
        endpoint,
        headers={**_internal_headers(), "x-asl-internal-token": internal_token},
        json={
            "evidence_url": f"{api_url}/internal/run-events/{uuid.uuid4()}",
            "token": payment_token,
        },
        timeout=10.0,
    )
    assert wrong_run.status_code == 422


async def test_no_channel_means_disabled_and_no_outbox_rows(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    """Without a channel, do not accumulate undeliverable queued evidence."""
    api_url = api_factory()
    run_id, _payment_token = _capability_fixture()
    async with httpx2.AsyncClient(base_url=api_url, timeout=20.0) as client:
        created = await client.post(
            f"{gate1_services['payment_url']}/internal/refunds",
            headers=_internal_headers(),
            json=_refund_body(run_id, key=f"key-{uuid.uuid4()}"),
        )
    assert created.status_code == 201, created.text
    assert created.json()["provider_evidence"]["status"] == "disabled"
    assert _outbox_rows(run_id) == []


def test_outbox_duplicate_key_is_scoped_per_run(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    api_url = api_factory()
    first_run, first_token = _capability_fixture()
    second_run, second_token = _capability_fixture()
    _register_channel(gate1_services["payment_url"], first_run, api_url=api_url, token=first_token)
    _register_channel(
        gate1_services["payment_url"], second_run, api_url=api_url, token=second_token
    )
    occurred_at = datetime.now(UTC)
    with psycopg.connect(_payment_dsn()) as conn, conn.transaction(), conn.cursor() as cur:
        first = _enqueue_evidence(
            cur,
            run_id=first_run,
            event_type="provider.effect.accepted",
            client_event_id="same-client-event",
            occurred_at=occurred_at,
            attributes={},
        )
        duplicate = _enqueue_evidence(
            cur,
            run_id=first_run,
            event_type="provider.effect.accepted",
            client_event_id="same-client-event",
            occurred_at=occurred_at,
            attributes={},
        )
        other_run = _enqueue_evidence(
            cur,
            run_id=second_run,
            event_type="provider.effect.accepted",
            client_event_id="same-client-event",
            occurred_at=occurred_at,
            attributes={},
        )
    assert first is True
    assert duplicate is False
    assert other_run is True
    assert len(_outbox_rows(first_run)) == 1
    assert len(_outbox_rows(second_run)) == 1


async def test_inline_commit_outbox_delivers_all_provider_events(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    api_url = api_factory()
    run_id, payment_token = _capability_fixture()
    _register_channel(gate1_services["payment_url"], run_id, api_url=api_url, token=payment_token)
    async with httpx2.AsyncClient(base_url=api_url, timeout=20.0) as client:
        created = await client.post(
            f"{gate1_services['payment_url']}/internal/refunds",
            headers=_internal_headers(),
            json=_refund_body(run_id, key=f"key-{uuid.uuid4()}"),
        )
        assert created.status_code == 201, created.text
        assert created.json()["provider_evidence"]["status"] == "queued"

        _flush_until_drained(run_id)
        events = await _wait_for_events(
            client,
            run_id,
            {
                "provider.effect.accepted",
                "provider.effect.committed",
                "read_model.effect.visible",
            },
        )
        operation_id = created.json()["provider_operation_id"]
        _refresh_read_model("CASE-G1-001", run_id, operation_id)
        _refresh_read_model("CASE-G1-001", run_id, operation_id)

    outbox = _outbox_rows(run_id)
    assert [row["event_type"] for row in outbox] == [
        "provider.effect.accepted",
        "provider.effect.committed",
        "read_model.effect.visible",
    ]
    assert all(row["delivered"] for row in outbox)
    provider_events = {
        event["event_type"]: event
        for event in events
        if event["event_type"].startswith("provider.")
    }
    assert provider_events["provider.effect.committed"]["source_component"] == ("payment_simulator")
    assert provider_events["provider.effect.committed"]["attributes"]["provenance"] == (
        "component_reported"
    )
    assert provider_events["provider.effect.accepted"]["attributes"].get("durable_effect") is None
    read_model = next(
        event for event in events if event["event_type"] == "read_model.effect.visible"
    )
    assert read_model["attributes"]["authoritative"] is False


async def test_idempotent_replay_does_not_duplicate_provider_evidence(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    api_url = api_factory()
    run_id, payment_token = _capability_fixture()
    _register_channel(gate1_services["payment_url"], run_id, api_url=api_url, token=payment_token)
    key = f"key-{uuid.uuid4()}"
    async with httpx2.AsyncClient(base_url=api_url, timeout=20.0) as client:
        first = await client.post(
            f"{gate1_services['payment_url']}/internal/refunds",
            headers=_internal_headers(),
            json=_refund_body(run_id, key=key),
        )
        second = await client.post(
            f"{gate1_services['payment_url']}/internal/refunds",
            headers=_internal_headers(),
            json=_refund_body(run_id, key=key),
        )
    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text
    assert second.json()["provider_evidence"]["status"] == "duplicate"
    outbox = _outbox_rows(run_id)
    assert [row["event_type"] for row in outbox] == [
        "provider.effect.accepted",
        "provider.effect.committed",
        "read_model.effect.visible",
    ]
    assert len({row["client_event_id"] for row in outbox}) == 3


async def test_cancel_before_commit_emits_durable_provider_event(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    api_url = api_factory()
    run_id, payment_token = _capability_fixture()
    _register_channel(gate1_services["payment_url"], run_id, api_url=api_url, token=payment_token)
    async with httpx2.AsyncClient(base_url=api_url, timeout=20.0) as client:
        created = await client.post(
            f"{gate1_services['payment_url']}/internal/refunds",
            headers=_internal_headers(),
            json=_refund_body(run_id, key=f"key-{uuid.uuid4()}", detached=True),
        )
        assert created.status_code == 201, created.text
        operation_id = created.json()["provider_operation_id"]
        cancelled = await client.post(
            f"{gate1_services['payment_url']}/internal/refunds/{operation_id}/cancel",
            headers=_internal_headers(),
            params={"run_id": run_id},
        )
        assert cancelled.status_code == 200, cancelled.text
        assert cancelled.json()["status"] == "CANCELLED_BEFORE_COMMIT"
        assert cancelled.json()["provider_evidence"]["status"] == "queued"

        _flush_until_drained(run_id)
        events = await _wait_for_events(client, run_id, {"provider.job.cancelled_before_commit"})

    cancelled_event = next(
        event for event in events if event["event_type"] == "provider.job.cancelled_before_commit"
    )
    assert cancelled_event["source_component"] == "payment_simulator"
    assert cancelled_event["attributes"]["durable_job_state"] is True


def test_restart_recovery_respects_disabled_read_model(
    gate1_services: dict[str, Any],
) -> None:
    run_id, _payment_token = _capability_fixture()
    operation_id = f"op-{uuid.uuid4()}"
    with psycopg.connect(_payment_dsn()) as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "INSERT INTO provider.refund_jobs "
            "(provider_operation_id, refund_case_id, order_id, provider_payment_id, "
            " amount_minor, currency, payload_hash, run_id, state, scheduled_commit_at, "
            " update_read_model, read_model_delay_ms) "
            "VALUES (%s, 'CASE-G1-001', 'ORDER-G1-001', 'PAY-G1-001', "
            " 100, 'USD', 'hash', %s, 'ACCEPTED', now() - interval '1 second', FALSE, 0)",
            (operation_id, run_id),
        )

    # The simulator's own sweeper may win this race; the state assertion below
    # is the deterministic check that restart recovery committed the job.
    _recover_due_jobs()
    with psycopg.connect(_payment_dsn()) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT state, read_model_due_at, read_model_refreshed_at "
            "FROM provider.refund_jobs WHERE provider_operation_id = %s",
            (operation_id,),
        )
        row = cur.fetchone()
        assert row is not None
        state, due_at, refreshed_at = row
    assert state == "COMMITTED"
    assert due_at is None
    assert refreshed_at is None
    assert not any(row["event_type"] == "read_model.effect.visible" for row in _outbox_rows(run_id))


def test_restart_recovery_commit_writes_and_delivers_provider_evidence(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    api_url = api_factory()
    run_id, payment_token = _capability_fixture()
    _register_channel(gate1_services["payment_url"], run_id, api_url=api_url, token=payment_token)
    operation_id = f"op-{uuid.uuid4()}"
    with psycopg.connect(_payment_dsn()) as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "INSERT INTO provider.refund_jobs "
            "(provider_operation_id, refund_case_id, order_id, provider_payment_id, "
            " amount_minor, currency, payload_hash, run_id, state, scheduled_commit_at, "
            " asl_attempt_id, asl_mcp_request_id, asl_logical_action_id) "
            "VALUES (%s, 'CASE-G1-001', 'ORDER-G1-001', 'PAY-G1-001', "
            " 100, 'USD', 'hash', %s, 'ACCEPTED', now() - interval '1 second', "
            " %s, %s, 'la-recovery')",
            (operation_id, run_id, str(uuid.uuid4()), str(uuid.uuid4())),
        )

    _recover_due_jobs()
    # The simulator's own sweeper may win this race; the durable job state and
    # outbox rows below are the deterministic checks.
    with psycopg.connect(_payment_dsn()) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT state FROM provider.refund_jobs WHERE provider_operation_id = %s",
            (operation_id,),
        )
        job_row = cur.fetchone()
    assert job_row is not None
    assert job_row[0] == "COMMITTED"
    assert _recover_due_jobs() == 0
    outbox = _outbox_rows(run_id)
    assert any(
        row["event_type"] == "provider.effect.committed" and not row["delivered"] for row in outbox
    )
    delivered_rows = _flush_until_delivered(run_id, "provider.effect.committed")
    assert any(
        row["event_type"] == "provider.effect.committed" and row["delivered"]
        for row in delivered_rows
    )


async def test_outbox_retries_after_delivery_failure_then_succeeds(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    api_url = api_factory()
    run_id, payment_token = _capability_fixture()
    _register_channel(
        gate1_services["payment_url"],
        run_id,
        api_url="http://127.0.0.1:1",
        token=payment_token,
    )
    async with httpx2.AsyncClient(base_url=api_url, timeout=20.0) as client:
        created = await client.post(
            f"{gate1_services['payment_url']}/internal/refunds",
            headers=_internal_headers(),
            json=_refund_body(run_id, key=f"key-{uuid.uuid4()}"),
        )
        assert created.status_code == 201, created.text
        _flush_evidence_outbox()
        failed = _outbox_rows(run_id)
        assert any(row["attempts"] >= 1 and not row["delivered"] for row in failed)

        _register_channel(
            gate1_services["payment_url"], run_id, api_url=api_url, token=payment_token
        )
        _flush_evidence_outbox()
        events = await _wait_for_events(client, run_id, {"provider.effect.committed"})

    assert any(row["delivered"] for row in _outbox_rows(run_id))
    assert any(event["event_type"] == "provider.effect.committed" for event in events)
