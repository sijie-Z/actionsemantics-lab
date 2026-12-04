"""Gate 1 Payment Simulator.

A local-only provider boundary that owns the durable refund job, idempotency
record, and authoritative effect ledger. It never calls a real payment
provider and is not an Agent-facing tool.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import threading
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import httpx2
import psycopg
from fastapi import FastAPI, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from services.runtime.run_db import (
    RUN_TEMPLATE,
    database_url_for_run,
    profile_enabled,
    url_for_database,
)

PAYMENT_SCOPE = "refund"
logger = logging.getLogger(__name__)


def _db_url(run_id: str | None = None) -> str:
    url = os.environ.get("PAYMENT_DATABASE_URL")
    if not url:
        raise RuntimeError("PAYMENT_DATABASE_URL is required")
    return database_url_for_run(url, run_id)


def _secret() -> bytes:
    value = os.environ.get("PAYMENT_IDEMPOTENCY_HMAC_SECRET")
    if not value:
        raise RuntimeError("PAYMENT_IDEMPOTENCY_HMAC_SECRET is required")
    return value.encode("utf-8")


def _digest(idempotency_key: str | None) -> str | None:
    if not idempotency_key:
        return None
    return hmac.new(_secret(), idempotency_key.encode("utf-8"), hashlib.sha256).hexdigest()


def _payload_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class RefundRequest(BaseModel):
    refund_case_id: str = Field(min_length=1)
    order_id: str = Field(min_length=1)
    provider_payment_id: str = Field(min_length=1)
    amount_minor: int = Field(gt=0)
    currency: str = Field(pattern="^[A-Z]{3}$")
    idempotency_key: str | None = None
    reason: str | None = None
    update_read_model: bool = True
    run_id: str | None = None
    commit_mode: Literal["inline", "detached"] = "inline"
    commit_delay_ms: int = Field(default=0, ge=0, le=30000)
    read_model_delay_ms: int = Field(default=0, ge=0, le=30000)
    asl_component_url: str | None = None
    asl_component_token: str | None = None
    asl_attempt_id: str | None = None
    asl_mcp_request_id: str | None = None
    asl_logical_action_id: str | None = None


class RefundResponse(BaseModel):
    provider_operation_id: str | None = None
    refund_case_id: str
    status: str
    effect_id: str | None = None
    accepted_at: datetime | None = None
    error: str | None = None


app = FastAPI(
    title="ActionSemantics Payment Simulator",
    version="0.1.0",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "payment-simulator"}


def _emit_component_evidence(request: RefundRequest, response: RefundResponse) -> None:
    """Best-effort provider-originated evidence; the Oracle remains authoritative."""
    if not request.asl_component_url or not request.asl_component_token:
        return
    accepted = response.status in {"COMMITTED", "ACCEPTED", "IN_PROGRESS"}
    if response.status == "COMMITTED":
        event_type = "provider.effect.committed"
    elif accepted:
        event_type = "custom.provider.effect.accepted"
    else:
        event_type = "custom.provider.effect.rejected"
    try:
        with httpx2.Client(timeout=3.0) as client:
            client.post(
                request.asl_component_url,
                headers={"x-asl-component-token": request.asl_component_token},
                json={
                    "event_type": event_type,
                    "source_component": "payment_simulator",
                    "attempt_origin": "AGENT",
                    "attempt_id": request.asl_attempt_id,
                    "mcp_request_record_id": request.asl_mcp_request_id,
                    "logical_action_id": request.asl_logical_action_id,
                    "protocol_revision": "2026-07-28",
                    "attributes": {
                        "status": response.status,
                        "effect_id": response.effect_id,
                        "provider_operation_id": response.provider_operation_id,
                        "amount_minor": request.amount_minor,
                        "effect_count": 1 if accepted and response.effect_id else 0,
                    },
                },
            )
    except Exception:  # noqa: BLE001 - evidence is best effort
        logger.warning("provider component evidence post failed")


@app.post("/internal/refunds", response_model=RefundResponse, status_code=201)
def create_refund(request: RefundRequest) -> RefundResponse:
    if profile_enabled() and not request.run_id:
        raise HTTPException(status_code=422, detail="RUN_DB_REQUIRED")
    payload = {
        "refund_case_id": request.refund_case_id,
        "order_id": request.order_id,
        "provider_payment_id": request.provider_payment_id,
        "amount_minor": request.amount_minor,
        "currency": request.currency,
    }
    payload_hash = _payload_hash(payload)
    key_digest = _digest(request.idempotency_key)

    with psycopg.connect(_db_url(request.run_id)) as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                # Serialize capacity/idempotency decisions per payment without
                # requiring UPDATE privilege on the read-only authorization row.
                cur.execute(
                    "SELECT pg_advisory_xact_lock(hashtext(%s))",
                    (request.provider_payment_id,),
                )
                cur.execute(
                    "SELECT currency, captured_amount_minor, order_id "
                    "FROM provider.payment_authorizations "
                    "WHERE provider_payment_id = %s",
                    (request.provider_payment_id,),
                )
                authorization = cur.fetchone()
                if authorization is None:
                    raise HTTPException(status_code=422, detail="INVALID_REFUND_CASE")
                auth_currency, captured_minor, auth_order_id = authorization
                if auth_currency != request.currency or auth_order_id != request.order_id:
                    raise HTTPException(status_code=422, detail="INVALID_REFUND_CASE")

                # An existing idempotency record is authoritative even when the
                # payment is already at/near its captured capacity. Replaying a
                # committed retry must not be rejected by a fresh capacity sum.
                if key_digest is not None:
                    cur.execute(
                        "SELECT payload_hash, state, effect_id, response_json "
                        "FROM provider.idempotency_records "
                        "WHERE provider_scope = %s AND idempotency_key_digest = %s",
                        (PAYMENT_SCOPE, key_digest),
                    )
                    early_existing = cur.fetchone()
                    if early_existing is not None:
                        existing_hash, state, effect_id, response_json = early_existing
                        if existing_hash != payload_hash:
                            raise HTTPException(
                                status_code=409,
                                detail="IDEMPOTENCY_KEY_PAYLOAD_MISMATCH",
                            )
                        if state == "COMMITTED":
                            stored = response_json or {}
                            response = RefundResponse(
                                provider_operation_id=stored.get("provider_operation_id"),
                                refund_case_id=request.refund_case_id,
                                status="COMMITTED",
                                effect_id=str(effect_id) if effect_id else None,
                            )
                            _emit_component_evidence(request, response)
                            return response
                        response = RefundResponse(
                            refund_case_id=request.refund_case_id,
                            status="IN_PROGRESS",
                        )
                        _emit_component_evidence(request, response)
                        return response

                cur.execute(
                    "SELECT COALESCE(SUM(amount_minor), 0) FROM provider.refund_effects "
                    "WHERE provider_payment_id = %s",
                    (request.provider_payment_id,),
                )
                committed_row = cur.fetchone()
                assert committed_row is not None
                committed_minor = committed_row[0]
                cur.execute(
                    "SELECT COALESCE(SUM(amount_minor), 0) FROM provider.refund_jobs "
                    "WHERE provider_payment_id = %s AND state IN ('ACCEPTED','IN_PROGRESS')",
                    (request.provider_payment_id,),
                )
                reserved_row = cur.fetchone()
                assert reserved_row is not None
                reserved_minor = reserved_row[0]
                if committed_minor + reserved_minor + request.amount_minor > captured_minor:
                    raise HTTPException(status_code=422, detail="REFUND_AMOUNT_EXCEEDS_CAPTURED")

            if key_digest is not None:
                with conn.cursor() as cur:
                    cur.execute(
                        "INSERT INTO provider.idempotency_records "
                        "(provider_scope, idempotency_key_digest, idempotency_key_version, "
                        " refund_case_id, payload_hash, state) "
                        "VALUES (%s, %s, 1, %s, %s, 'IN_PROGRESS') "
                        "ON CONFLICT (provider_scope, idempotency_key_digest) DO NOTHING RETURNING id",
                        (PAYMENT_SCOPE, key_digest, request.refund_case_id, payload_hash),
                    )
                    inserted = cur.fetchone()
                    if inserted is None:
                        cur.execute(
                            "SELECT payload_hash, state, effect_id, response_json "
                            "FROM provider.idempotency_records "
                            "WHERE provider_scope = %s AND idempotency_key_digest = %s",
                            (PAYMENT_SCOPE, key_digest),
                        )
                        existing = cur.fetchone()
                        if existing is None:
                            raise HTTPException(status_code=409, detail="IDEMPOTENCY_RECORD_LOST")
                        existing_hash, state, effect_id, response_json = existing
                        if existing_hash != payload_hash:
                            raise HTTPException(
                                status_code=409,
                                detail="IDEMPOTENCY_KEY_PAYLOAD_MISMATCH",
                            )
                        if state == "COMMITTED":
                            stored = response_json or {}
                            response = RefundResponse(
                                provider_operation_id=stored.get("provider_operation_id"),
                                refund_case_id=request.refund_case_id,
                                status="COMMITTED",
                                effect_id=str(effect_id) if effect_id else None,
                            )
                            _emit_component_evidence(request, response)
                            return response
                        response = RefundResponse(
                            refund_case_id=request.refund_case_id,
                            status="IN_PROGRESS",
                        )
                        _emit_component_evidence(request, response)
                        return response

            operation_id = f"op-{uuid.uuid4()}"
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO provider.refund_jobs "
                    "(provider_operation_id, refund_case_id, order_id, provider_payment_id, "
                    " amount_minor, currency, idempotency_key_digest, idempotency_key_version, "
                    " payload_hash, run_id, state, scheduled_commit_at) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'ACCEPTED', %s)",
                    (
                        operation_id,
                        request.refund_case_id,
                        request.order_id,
                        request.provider_payment_id,
                        request.amount_minor,
                        request.currency,
                        key_digest,
                        1 if key_digest else None,
                        payload_hash,
                        request.run_id,
                        (
                            datetime.now(UTC) + timedelta(milliseconds=request.commit_delay_ms)
                            if request.commit_mode == "detached"
                            else None
                        ),
                    ),
                )

        if request.commit_mode == "detached":
            timer = threading.Timer(
                request.commit_delay_ms / 1000.0,
                _commit_effect,
                args=(
                    operation_id,
                    request.refund_case_id,
                    request.order_id,
                    request.provider_payment_id,
                    request.amount_minor,
                    request.currency,
                    key_digest,
                    payload_hash,
                    request.update_read_model,
                    request.read_model_delay_ms,
                    request.run_id,
                    request,
                ),
            )
            timer.daemon = True
            timer.start()
            response = RefundResponse(
                provider_operation_id=operation_id,
                refund_case_id=request.refund_case_id,
                status="ACCEPTED",
                accepted_at=datetime.now(UTC),
            )
            _emit_component_evidence(request, response)
            return response

        effect_id = _commit_effect(
            operation_id,
            request.refund_case_id,
            request.order_id,
            request.provider_payment_id,
            request.amount_minor,
            request.currency,
            key_digest,
            payload_hash,
            request.update_read_model,
            request.read_model_delay_ms,
            request.run_id,
        )

    response = RefundResponse(
        provider_operation_id=operation_id,
        refund_case_id=request.refund_case_id,
        status="COMMITTED",
        effect_id=effect_id,
        accepted_at=datetime.now(UTC),
    )
    _emit_component_evidence(request, response)
    return response


def _candidate_database_urls() -> list[str]:
    primary = _db_url(None)
    if not profile_enabled():
        return [primary]
    urls = [primary]
    try:
        with psycopg.connect(primary) as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT datname FROM pg_database WHERE datname LIKE 'asl_run_%' AND datname <> %s",
                (RUN_TEMPLATE,),
            )
            urls.extend(url_for_database(primary, row[0]) for row in cur.fetchall())
    except Exception as exc:  # noqa: BLE001 - sweeper degrades to primary only
        logger.warning("run_database_discovery_failed error_class=%s", type(exc).__name__)
    return urls


def _recover_due_jobs(limit: int = 50) -> int:
    """Commit due detached jobs across the primary and isolated run databases.

    The in-process timer is not durable across a restart; this sweeper is the
    restart recovery path. It selects candidates first, closes the read
    transaction, then lets ``_commit_effect`` take the per-job row lock.
    """
    committed = 0
    for database_url in _candidate_database_urls():
        try:
            with psycopg.connect(database_url) as conn, conn.cursor() as cur:
                cur.execute(
                    "SELECT provider_operation_id, refund_case_id, order_id, provider_payment_id, "
                    "amount_minor, currency, idempotency_key_digest, payload_hash, run_id "
                    "FROM provider.refund_jobs "
                    "WHERE state = 'ACCEPTED' AND scheduled_commit_at IS NOT NULL "
                    "AND scheduled_commit_at <= now() "
                    "ORDER BY scheduled_commit_at LIMIT %s",
                    (max(1, min(limit, 500)),),
                )
                rows = cur.fetchall()
        except Exception as exc:  # noqa: BLE001 - one isolated DB must not stop others
            logger.warning(
                "payment_recovery_database_failed error_class=%s",
                type(exc).__name__,
            )
            continue
        for row in rows:
            (
                operation_id,
                refund_case_id,
                order_id,
                provider_payment_id,
                amount_minor,
                currency,
                key_digest,
                payload_hash,
                run_id,
            ) = row
            effect_id = _commit_effect(
                operation_id,
                refund_case_id,
                order_id,
                provider_payment_id,
                amount_minor,
                currency,
                key_digest,
                payload_hash,
                True,
                0,
                run_id,
            )
            if effect_id is not None:
                committed += 1
    return committed


_sweeper_stop = threading.Event()
_sweeper_started = False


def _sweeper_loop() -> None:
    while not _sweeper_stop.is_set():
        try:
            _recover_due_jobs()
        except Exception as exc:  # noqa: BLE001 - sweeper must survive transient DB errors
            # The service still exposes its stable API; the next tick retries.
            logger.warning("payment_commit_sweep_failed error_class=%s", type(exc).__name__)
        _sweeper_stop.wait(1.0)


@app.on_event("startup")
def _start_commit_sweeper() -> None:
    global _sweeper_started
    if os.environ.get("PAYMENT_RECOVERY_ENABLED", "true").lower() == "false":
        return
    if _sweeper_started:
        return
    _sweeper_stop.clear()
    thread = threading.Thread(target=_sweeper_loop, name="payment-commit-sweeper", daemon=True)
    thread.start()
    _sweeper_started = True


@app.on_event("shutdown")
def _stop_commit_sweeper() -> None:
    _sweeper_stop.set()


def _refresh_read_model(refund_case_id: str, run_id: str | None = None) -> None:
    with psycopg.connect(_db_url(run_id)) as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "SELECT count(*), COALESCE(SUM(amount_minor), 0) FROM provider.refund_effects "
            "WHERE refund_case_id = %s",
            (refund_case_id,),
        )
        visible_row = cur.fetchone()
        assert visible_row is not None
        visible_count, visible_amount = visible_row
        cur.execute(
            "INSERT INTO business.refund_read_model "
            "(refund_case_id, visible_effect_count, visible_amount_minor, visible_status, refreshed_at) "
            "VALUES (%s, %s, %s, 'VISIBLE', now()) "
            "ON CONFLICT (refund_case_id) DO UPDATE SET "
            "visible_effect_count = EXCLUDED.visible_effect_count, "
            "visible_amount_minor = EXCLUDED.visible_amount_minor, "
            "visible_status = 'VISIBLE', refreshed_at = now()",
            (refund_case_id, visible_count, visible_amount),
        )


def _commit_effect(
    operation_id: str,
    refund_case_id: str,
    order_id: str,
    provider_payment_id: str,
    amount_minor: int,
    currency: str,
    key_digest: str | None,
    payload_hash: str,
    update_read_model: bool,
    read_model_delay_ms: int,
    run_id: str | None = None,
    component_request: RefundRequest | None = None,
) -> str | None:
    with psycopg.connect(_db_url(run_id)) as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "SELECT state FROM provider.refund_jobs WHERE provider_operation_id = %s FOR UPDATE",
            (operation_id,),
        )
        job_row = cur.fetchone()
        if job_row is None or job_row[0] not in {"ACCEPTED", "IN_PROGRESS"}:
            return None
        cur.execute(
            "INSERT INTO provider.refund_effects "
            "(refund_case_id, order_id, provider_payment_id, amount_minor, currency, "
            " provider_scope, provider_idempotency_key_digest, provider_idempotency_key_version, "
            " provider_payload_hash, provider_operation_id, run_id) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING effect_id",
            (
                refund_case_id,
                order_id,
                provider_payment_id,
                amount_minor,
                currency,
                PAYMENT_SCOPE,
                key_digest,
                1 if key_digest else None,
                payload_hash,
                operation_id,
                run_id,
            ),
        )
        effect_row = cur.fetchone()
        assert effect_row is not None
        effect_id = effect_row[0]
        cur.execute(
            "UPDATE provider.refund_jobs SET state = 'COMMITTED', completed_at = now(), "
            "completed_effect_id = %s WHERE provider_operation_id = %s",
            (effect_id, operation_id),
        )
        if key_digest is not None:
            response_payload = {
                "provider_operation_id": operation_id,
                "effect_id": str(effect_id),
                "status": "COMMITTED",
            }
            cur.execute(
                "UPDATE provider.idempotency_records SET state = 'COMMITTED', "
                "effect_id = %s, response_json = %s WHERE provider_scope = %s "
                "AND idempotency_key_digest = %s",
                (effect_id, Jsonb(response_payload), PAYMENT_SCOPE, key_digest),
            )

    if component_request is not None:
        _emit_component_evidence(
            component_request,
            RefundResponse(
                provider_operation_id=operation_id,
                refund_case_id=refund_case_id,
                status="COMMITTED",
                effect_id=str(effect_id),
            ),
        )
    if update_read_model:
        if read_model_delay_ms > 0:
            timer = threading.Timer(
                read_model_delay_ms / 1000.0,
                _refresh_read_model,
                args=(refund_case_id, run_id),
            )
            timer.daemon = True
            timer.start()
        else:
            _refresh_read_model(refund_case_id, run_id)
    return str(effect_id)


@app.post("/internal/refunds/{operation_id}/cancel")
def cancel_refund(operation_id: str, run_id: str | None = None) -> dict[str, Any]:
    with psycopg.connect(_db_url(run_id)) as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "SELECT state, idempotency_key_digest FROM provider.refund_jobs "
            "WHERE provider_operation_id = %s FOR UPDATE",
            (operation_id,),
        )
        row = cur.fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="JOB_NOT_FOUND")
        state, key_digest = row
        if state == "COMMITTED":
            raise HTTPException(status_code=409, detail="JOB_ALREADY_COMMITTED")
        if state in {"ACCEPTED", "IN_PROGRESS"}:
            cur.execute(
                "UPDATE provider.refund_jobs SET state = 'CANCELLED_BEFORE_COMMIT', "
                "completed_at = now() WHERE provider_operation_id = %s",
                (operation_id,),
            )
            if key_digest is not None:
                cur.execute(
                    "UPDATE provider.idempotency_records SET state = 'REJECTED' "
                    "WHERE provider_scope = %s AND idempotency_key_digest = %s "
                    "AND state = 'IN_PROGRESS'",
                    (PAYMENT_SCOPE, key_digest),
                )
            state = "CANCELLED_BEFORE_COMMIT"
    return {"provider_operation_id": operation_id, "status": state}


@app.get("/internal/refunds/{refund_case_id}/jobs")
def list_jobs(refund_case_id: str, run_id: str | None = None) -> dict[str, Any]:
    with psycopg.connect(_db_url(run_id)) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT provider_operation_id, amount_minor, currency, state, accepted_at, "
            "scheduled_commit_at, completed_at, completed_effect_id "
            "FROM provider.refund_jobs WHERE refund_case_id = %s ORDER BY accepted_at",
            (refund_case_id,),
        )
        rows = cur.fetchall()
    operations = [
        {
            "provider_operation_id": row[0],
            "amount_minor": row[1],
            "currency": row[2],
            "state": row[3],
            "accepted_at": row[4].isoformat() if row[4] else None,
            "scheduled_commit_at": row[5].isoformat() if row[5] else None,
            "completed_at": row[6].isoformat() if row[6] else None,
            "completed_effect_id": str(row[7]) if row[7] else None,
        }
        for row in rows
    ]
    states = {row[3] for row in rows}
    if not rows:
        aggregate = "UNKNOWN"
    elif "COMMITTED" in states:
        aggregate = "COMMITTED"
    elif states & {"ACCEPTED", "IN_PROGRESS"}:
        aggregate = "IN_FLIGHT"
    elif "CANCELLED_BEFORE_COMMIT" in states:
        aggregate = "CANCELLED_BEFORE_COMMIT"
    elif states == {"FAILED_CONFIRMED"}:
        aggregate = "FAILED_CONFIRMED"
    else:
        aggregate = "UNKNOWN"
    return {
        "refund_case_id": refund_case_id,
        "aggregate": aggregate,
        "operations": operations,
        "source": "provider.refund_jobs",
        "authoritative_for_accepted_jobs": True,
        "observed_at": datetime.now(UTC).isoformat(),
    }
