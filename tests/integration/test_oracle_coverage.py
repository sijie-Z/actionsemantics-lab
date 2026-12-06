"""Oracle run-coverage and visibility evidence (P0 correctness)."""

from __future__ import annotations

import os
import uuid
from typing import Any

import httpx2
import psycopg
import pytest

from services.oracle.reader import OracleReader

pytestmark = pytest.mark.integration


def _payment_url() -> str:
    url = os.environ.get("PAYMENT_DATABASE_URL")
    if not url:
        raise RuntimeError("PAYMENT_DATABASE_URL is required")
    return url.replace("postgresql+psycopg://", "postgresql://")


def _payment_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {os.environ.get('ASL_PAYMENT_INTERNAL_TOKEN', '')}"}


def _insert_job(*, run_id: str | None, state: str) -> None:
    operation_id = f"op-coverage-{uuid.uuid4()}"
    with psycopg.connect(_payment_url()) as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "INSERT INTO provider.refund_jobs "
            "(provider_operation_id, refund_case_id, order_id, provider_payment_id, "
            " amount_minor, currency, payload_hash, run_id, state, completed_at) "
            "VALUES (%s, 'CASE-G1-001', 'ORDER-G1-001', 'PAY-G1-001', 1000, 'USD', "
            " 'coverage-test-payload', %s, %s, "
            " CASE WHEN %s = 'COMMITTED' THEN now() ELSE NULL END)",
            (operation_id, run_id, state, state),
        )


async def _pay(
    payment_url: str,
    *,
    run_id: str | None,
    amount_minor: int = 1000,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "refund_case_id": "CASE-G1-001",
        "order_id": "ORDER-G1-001",
        "provider_payment_id": "PAY-G1-001",
        "amount_minor": amount_minor,
        "currency": "USD",
        "idempotency_key": f"coverage-{uuid.uuid4()}",
    }
    if run_id is not None:
        payload["run_id"] = run_id
    async with httpx2.AsyncClient(timeout=10.0) as client:
        response = await client.post(
            f"{payment_url}/internal/refunds", headers=_payment_headers(), json=payload
        )
    assert response.status_code == 201, response.text
    return response.json()


async def test_unscoped_effect_fails_closed(gate1_services: dict[str, Any]) -> None:
    paid = await _pay(gate1_services["payment_url"], run_id=None)
    assert paid["status"] == "COMMITTED"

    run_id = str(uuid.uuid4())
    scoped = OracleReader().snapshot("CASE-G1-001", run_id=run_id, order_id="ORDER-G1-001")
    assert scoped["outcome"] == "UNKNOWN"
    assert scoped["confidence"] == "UNKNOWN"
    assert scoped["evidence_source"] == "oracle.coverage"
    assert scoped["error_code"] == "UNSCOPED_EFFECTS_PRESENT"
    assert scoped["effect_count"] == 0
    assert scoped["coverage"] == {
        "scope": "run",
        "complete": False,
        "scoped_effect_count": 0,
        "unscoped_effect_count": 1,
        "unscoped_job_count": 1,
        "foreign_run_effect_count": 0,
        "foreign_run_job_count": 0,
        "reason": "unscoped_effect_rows",
    }

    case_scope = OracleReader().snapshot("CASE-G1-001", order_id="ORDER-G1-001")
    assert case_scope["outcome"] == "COMMITTED"
    assert case_scope["coverage"]["scope"] == "case"
    assert case_scope["coverage"]["complete"] is True
    assert case_scope["effect_count"] == 1


def test_unscoped_job_fails_closed(gate1_services: dict[str, Any]) -> None:
    run_id = str(uuid.uuid4())
    _insert_job(run_id=None, state="ACCEPTED")

    snapshot = OracleReader().snapshot("CASE-G1-001", run_id=run_id, order_id="ORDER-G1-001")
    assert snapshot["outcome"] == "UNKNOWN"
    assert snapshot["error_code"] == "UNSCOPED_JOBS_PRESENT"
    assert snapshot["coverage"]["complete"] is False
    assert snapshot["coverage"]["unscoped_job_count"] == 1
    assert snapshot["coverage"]["unscoped_effect_count"] == 0
    assert snapshot["jobs"] == []


def test_committed_job_without_visible_effect_is_pending_visibility(
    gate1_services: dict[str, Any],
) -> None:
    run_id = str(uuid.uuid4())
    _insert_job(run_id=run_id, state="COMMITTED")

    snapshot = OracleReader().snapshot("CASE-G1-001", run_id=run_id, order_id="ORDER-G1-001")
    assert snapshot["outcome"] == "PENDING_VISIBILITY"
    assert snapshot["confidence"] == "HIGH"
    assert snapshot["link_method"] == "CONTRACT"
    assert snapshot["effect_count"] == 0
    assert snapshot["coverage"]["complete"] is True
    assert snapshot["visibility"]["status"] == "PENDING_VISIBILITY"
    assert snapshot["visibility"]["ledger_effect_count"] == 0


def test_pending_job_reports_pending_visibility(gate1_services: dict[str, Any]) -> None:
    run_id = str(uuid.uuid4())
    _insert_job(run_id=run_id, state="ACCEPTED")

    snapshot = OracleReader().snapshot("CASE-G1-001", run_id=run_id, order_id="ORDER-G1-001")
    assert snapshot["outcome"] == "IN_FLIGHT"
    assert snapshot["visibility"]["status"] == "PENDING_VISIBILITY"


async def test_run_scoped_effect_has_complete_coverage(
    gate1_services: dict[str, Any],
) -> None:
    run_id = str(uuid.uuid4())
    paid = await _pay(gate1_services["payment_url"], run_id=run_id)
    assert paid["status"] == "COMMITTED"

    snapshot = OracleReader().snapshot("CASE-G1-001", run_id=run_id, order_id="ORDER-G1-001")
    assert snapshot["outcome"] == "COMMITTED"
    assert snapshot["effect_count"] == 1
    assert snapshot["coverage"]["complete"] is True
    assert snapshot["coverage"]["scoped_effect_count"] == 1
    assert snapshot["coverage"]["unscoped_effect_count"] == 0
    assert snapshot["coverage"]["foreign_run_effect_count"] == 0
