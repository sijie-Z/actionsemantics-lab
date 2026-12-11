"""Provider evidence hardening: pre-job rejection, backoff, dead letters, replay."""

from __future__ import annotations

import os
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx2
import psycopg
import pytest

from services.payment_simulator import app as payment_app
from services.payment_simulator.app import _enqueue_evidence, _flush_evidence_outbox
from services.runtime.component_evidence import EvidenceDeliveryError, hash_component_token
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


def _internal_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {os.environ.get('ASL_PAYMENT_API_TOKEN', '')}"}


def _capability_fixture() -> tuple[str, str]:
    store = RunStore()
    run_id = store.create_fixture_run()["run_id"]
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


def _register_channel(payment_url: str, run_id: str, *, api_url: str, token: str) -> None:
    headers = _internal_headers()
    internal_token = os.environ.get("ASL_PAYMENT_EVIDENCE_TOKEN", "").strip()
    if internal_token:
        headers["x-asl-internal-token"] = internal_token
    response = httpx2.put(
        f"{payment_url}/internal/runs/{run_id}/evidence",
        headers=headers,
        json={
            "evidence_url": f"{api_url}/internal/run-events/{run_id}",
            "token": token,
        },
        timeout=10.0,
    )
    assert response.status_code == 200, response.text


def _enqueue_test_row(run_id: str, event_type: str = "provider.effect.accepted") -> None:
    with psycopg.connect(_payment_dsn()) as conn, conn.transaction(), conn.cursor() as cur:
        inserted = _enqueue_evidence(
            cur,
            run_id=run_id,
            event_type=event_type,
            client_event_id=f"{uuid.uuid4()}:{event_type}",
            occurred_at=datetime.now(UTC),
            attributes={"test": True},
        )
    assert inserted is True


def _outbox_rows(run_id: str) -> list[dict[str, Any]]:
    with psycopg.connect(_payment_dsn()) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT id, event_type, attempts, delivered_at, dead_lettered_at, "
            "dead_letter_reason, next_attempt_at, replay_count, payload "
            "FROM provider.evidence_outbox WHERE run_id = %s ORDER BY id",
            (run_id,),
        )
        rows = cur.fetchall()
    return [
        {
            "id": row[0],
            "event_type": row[1],
            "attempts": row[2],
            "delivered": row[3] is not None,
            "dead_lettered_at": row[4],
            "dead_letter_reason": row[5],
            "next_attempt_at": row[6],
            "replay_count": row[7],
            "payload": row[8],
        }
        for row in rows
    ]


def _flush_until_delivered(
    run_id: str, event_type: str, *, attempts: int = 20
) -> list[dict[str, Any]]:
    rows = _outbox_rows(run_id)
    for _ in range(attempts):
        _flush_evidence_outbox()
        rows = _outbox_rows(run_id)
        if any(row["event_type"] == event_type and row["delivered"] for row in rows):
            return rows
        time.sleep(0.2)
    return rows


def _wait_events(
    api_url: str, run_id: str, event_types: set[str], *, timeout: float = 10.0
) -> list[dict[str, Any]]:
    deadline = time.monotonic() + timeout
    events: list[dict[str, Any]] = []
    while time.monotonic() < deadline:
        response = httpx2.get(
            f"{api_url}/api/v1/runs/{run_id}/events",
            headers={"Authorization": f"Bearer {TOKEN}"},
            timeout=5.0,
        )
        assert response.status_code == 200, response.text
        events = response.json()
        if event_types.issubset({event["event_type"] for event in events}):
            return events
        time.sleep(0.1)
    return events


def test_capacity_rejection_emits_pre_job_provider_evidence(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    api_url = api_factory()
    run_id, token = _capability_fixture()
    _register_channel(gate1_services["payment_url"], run_id, api_url=api_url, token=token)
    store = RunStore()
    action_id = store.create_logical_action(run_id)
    attempt_id = store.create_attempt(action_id, attempt_no=1)
    request_id = store.record_request(
        attempt_id,
        jsonrpc_request_id=1,
        method="tools/call",
        tool_name="issue_refund",
        protocol_profile="mcp-http-2026-07-28",
    )
    body = {
        "refund_case_id": "CASE-G1-001",
        "order_id": "ORDER-G1-001",
        "provider_payment_id": "PAY-G1-001",
        "amount_minor": 20000,
        "currency": "USD",
        "idempotency_key": f"reject-{uuid.uuid4()}",
        "run_id": run_id,
        "asl_attempt_id": attempt_id,
        "asl_mcp_request_id": request_id,
        "asl_logical_action_id": action_id,
    }
    response = httpx2.post(
        f"{gate1_services['payment_url']}/internal/refunds",
        json=body,
        headers=_internal_headers(),
        timeout=10.0,
    )
    assert response.status_code == 422, response.text
    assert response.json()["detail"] == "REFUND_AMOUNT_EXCEEDS_CAPTURED"

    rows = _outbox_rows(run_id)
    rejections = [row for row in rows if row["event_type"] == "custom.provider.effect.rejected"]
    assert rejections, rows
    assert rejections[0]["payload"]["attributes"]["rejection_phase"] == "pre_job"

    _flush_until_delivered(run_id, "custom.provider.effect.rejected")
    events = _wait_events(api_url, run_id, {"custom.provider.effect.rejected"})
    event = next(item for item in events if item["event_type"] == "custom.provider.effect.rejected")
    assert event["source_component"] == "payment_simulator"
    assert event["attempt_id"] == attempt_id
    assert event["mcp_request_record_id"] == request_id
    assert event["logical_action_id"] == action_id
    attributes = event["attributes"]
    assert attributes["job_created"] is False
    assert attributes["effect_created"] is False
    assert attributes["rejection_code"] == "REFUND_AMOUNT_EXCEEDS_CAPTURED"
    assert attributes["retryable"] is False
    assert attributes["http_status"] == 422


def test_transient_delivery_failure_backs_off_without_dead_letter(
    gate1_services: dict[str, Any],
) -> None:
    run_id, token = _capability_fixture()
    _register_channel(
        gate1_services["payment_url"],
        run_id,
        api_url="http://127.0.0.1:9",
        token=token,
    )
    _enqueue_test_row(run_id)
    _flush_evidence_outbox()
    row = _outbox_rows(run_id)[0]
    assert row["delivered"] is False
    assert row["dead_lettered_at"] is None
    assert row["attempts"] >= 1
    assert row["next_attempt_at"] > datetime.now(UTC) + timedelta(seconds=0.5)


def test_permanent_failure_dead_letters_and_manual_replay_delivers(
    api_factory: Any, gate1_services: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    api_url = api_factory()
    run_id, token = _capability_fixture()
    original_post = payment_app.post_evidence

    def fail_permanently(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        raise EvidenceDeliveryError("HTTP_422", status_code=422)

    # Patch before the background sweeper can see the row, so every delivery
    # path (test flush and periodic sweep) classifies it as a permanent failure.
    monkeypatch.setattr(payment_app, "post_evidence", fail_permanently)
    _register_channel(
        gate1_services["payment_url"],
        run_id,
        api_url="http://127.0.0.1:9",
        token=token,
    )
    _enqueue_test_row(run_id, "provider.effect.accepted")

    unauthenticated = httpx2.get(
        f"{gate1_services['payment_url']}/internal/v1/evidence-outbox/status", timeout=5.0
    )
    assert unauthenticated.status_code == 401

    _flush_evidence_outbox()
    row = _outbox_rows(run_id)[0]
    assert row["dead_lettered_at"] is not None
    assert row["dead_letter_reason"] == "PERMANENT_HTTP_422"
    assert row["attempts"] == 1

    status = httpx2.get(
        f"{gate1_services['payment_url']}/internal/v1/evidence-outbox/status",
        headers=_internal_headers(),
        timeout=5.0,
    )
    assert status.status_code == 200, status.text
    assert status.json()["dead_letter"] >= 1

    # Restore real delivery and point the channel at the API before replay, so
    # a periodic sweep that races the replay delivers instead of dead-lettering.
    monkeypatch.setattr(payment_app, "post_evidence", original_post)
    _register_channel(gate1_services["payment_url"], run_id, api_url=api_url, token=token)

    replay = httpx2.post(
        f"{gate1_services['payment_url']}/internal/v1/evidence-outbox/{row['id']}/replay",
        params={"run_id": run_id},
        headers=_internal_headers(),
        timeout=5.0,
    )
    assert replay.status_code == 200, replay.text
    rows = _flush_until_delivered(run_id, "provider.effect.accepted")
    assert rows[0]["delivered"] is True
    assert rows[0]["replay_count"] == 1
    assert rows[0]["dead_lettered_at"] is None

    events = _wait_events(api_url, run_id, {"provider.effect.accepted"})
    assert any(event["event_type"] == "provider.effect.accepted" for event in events)
