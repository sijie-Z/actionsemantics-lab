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
import random
import threading
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, NoReturn
from urllib.parse import urlsplit

import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from services.runtime.component_evidence import (
    EvidenceDeliveryError,
    legacy_payment_token_enabled,
    post_evidence,
)
from services.runtime.run_db import (
    RUN_TEMPLATE,
    database_name_for_run,
    database_url_for_run,
    profile_enabled,
    url_for_database,
)
from services.security.log_redaction import install as install_log_redaction

PAYMENT_SCOPE = "refund"
OUTBOX_MAX_ATTEMPTS = 20
OUTBOX_MAX_AGE_SECONDS = 30 * 60
OUTBOX_BACKOFF_SECONDS = (1, 2, 4, 8, 16, 32, 60)
logger = logging.getLogger(__name__)

install_log_redaction()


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


# Per-caller internal tokens. The legacy shared token is accepted only when
# ASL_ALLOW_LEGACY_PAYMENT_BEARER explicitly opts in; Compose uses the
# per-service tokens so the shared secret has no default place in the topology.
PAYMENT_CALLER_TOKEN_ENVS = (
    ("api", "ASL_PAYMENT_API_TOKEN"),
    ("mcp", "ASL_PAYMENT_MCP_TOKEN"),
    ("legacy", "ASL_PAYMENT_INTERNAL_TOKEN"),
)


REVOKED_TOKENS_ENV = "ASL_PAYMENT_REVOKED_TOKENS"


def _split_tokens(raw: str) -> list[str]:
    return [item.strip() for item in raw.split(",") if item.strip()]


def _configured_caller_tokens() -> list[tuple[str, str]]:
    """Return (caller, token) pairs; each env may hold comma-separated tokens.

    Comma-separated values support rotation: add the new token, deploy, then
    remove the old one. A token value may repeat within one caller but not
    across callers (that would be ambiguous and is rejected).
    """
    configured: list[tuple[str, str]] = []
    for caller, env_name in PAYMENT_CALLER_TOKEN_ENVS:
        if caller == "legacy" and not legacy_payment_token_enabled():
            continue
        configured.extend((caller, token) for token in _split_tokens(os.environ.get(env_name, "")))
    return configured


def _revoked_tokens() -> list[str]:
    return _split_tokens(os.environ.get(REVOKED_TOKENS_ENV, ""))


def require_internal_bearer(
    request: Request, authorization: str | None = Header(default=None)
) -> str:
    """Authenticate a payment ``/internal/*`` caller and return its identity.

    Tokens are read per request so tests and local restarts can configure them
    without re-importing this module. The supplied bearer is compared with every
    configured caller token (API, MCP, and legacy only when explicitly enabled)
    in constant time; the matched caller is stored on
    ``request.state.payment_caller``. Missing configuration fails closed with
    503; a missing, malformed or unknown bearer is 401 with the standard
    challenge. Values are never logged or echoed.
    """

    configured = _configured_caller_tokens()
    if not configured:
        raise HTTPException(503, "PAYMENT_AUTH_NOT_CONFIGURED")
    owners: dict[str, str] = {}
    for caller, token in configured:
        if owners.setdefault(token, caller) != caller:
            # The same secret configured for two callers would make the caller
            # identity depend on tuple order (and could downgrade scoping to
            # legacy). Require distinct tokens and fail closed until fixed.
            raise HTTPException(503, "PAYMENT_AUTH_AMBIGUOUS")
    if not authorization:
        raise HTTPException(401, "UNAUTHORIZED", headers={"WWW-Authenticate": "Bearer"})
    scheme, _, supplied = authorization.partition(" ")
    supplied = supplied.strip()
    if scheme.lower() != "bearer" or not supplied:
        raise HTTPException(401, "UNAUTHORIZED", headers={"WWW-Authenticate": "Bearer"})
    supplied_bytes = supplied.encode("utf-8")
    revoked = False
    for token in _revoked_tokens():
        if hmac.compare_digest(supplied_bytes, token.encode("utf-8")):
            revoked = True
    if revoked:
        raise HTTPException(401, "UNAUTHORIZED", headers={"WWW-Authenticate": "Bearer"})
    matched: str | None = None
    for caller, token in configured:
        if hmac.compare_digest(supplied_bytes, token.encode("utf-8")):
            matched = caller
    if matched is None:
        raise HTTPException(401, "UNAUTHORIZED", headers={"WWW-Authenticate": "Bearer"})
    request.state.payment_caller = matched
    return matched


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
    amount_minor: int = Field(gt=0, strict=True)
    currency: str = Field(pattern="^[A-Z]{3}$")
    idempotency_key: str | None = None
    reason: str | None = None
    update_read_model: bool = True
    run_id: str | None = None
    commit_mode: Literal["inline", "detached"] = "inline"
    commit_delay_ms: int = Field(default=0, ge=0, le=30000)
    read_model_delay_ms: int = Field(default=0, ge=0, le=30000)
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
    provider_evidence: dict[str, Any] | None = None


class EvidenceChannelIn(BaseModel):
    evidence_url: str = Field(min_length=1)
    token: str = Field(min_length=1)


app = FastAPI(
    title="ActionSemantics Payment Simulator",
    version="0.2.0",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "payment-simulator"}


def _evidence_channel_exists(cur: psycopg.Cursor[Any], run_id: str | None) -> bool:
    if not run_id:
        return False
    cur.execute("SELECT 1 FROM provider.evidence_channels WHERE run_id = %s", (run_id,))
    return cur.fetchone() is not None


def _enqueue_evidence(
    cur: psycopg.Cursor[Any],
    *,
    run_id: str | None,
    event_type: str,
    client_event_id: str,
    occurred_at: datetime,
    attributes: dict[str, Any],
    attempt_id: str | None = None,
    request_record_id: str | None = None,
    logical_action_id: str | None = None,
    effect_id: str | None = None,
    link_method: str = "CONTRACT",
    confidence: str = "HIGH",
) -> bool:
    """Write one provider event into the durable outbox.

    This runs inside the transaction that changes the job/effect/read-model
    state, so a committed effect and its evidence either both exist or neither
    does. The flusher owns network delivery.
    """
    if not run_id:
        return False
    if not _evidence_channel_exists(cur, run_id):
        # No channel means component evidence is disabled for this run. Do not
        # grow an undeliverable outbox or claim queued delivery.
        return False
    payload: dict[str, Any] = {
        "event_type": event_type,
        "client_event_id": client_event_id,
        "occurred_at": occurred_at.isoformat(),
        "attempt_origin": "AGENT",
        "attempt_id": attempt_id,
        "mcp_request_record_id": request_record_id,
        "logical_action_id": logical_action_id,
        "effect_id": effect_id,
        "protocol_revision": "2026-07-28",
        "link_method": link_method,
        "confidence": confidence,
        "attributes": attributes,
    }
    cur.execute(
        "INSERT INTO provider.evidence_outbox "
        "(run_id, event_type, client_event_id, occurred_at, payload) "
        "VALUES (%s, %s, %s, %s, %s) "
        "ON CONFLICT (run_id, client_event_id) DO NOTHING RETURNING id",
        (run_id, event_type, client_event_id, occurred_at, Jsonb(payload)),
    )
    return cur.fetchone() is not None


def _pre_job_rejection_event_id(
    request: RefundRequest,
    *,
    code: str,
    payload_hash: str,
    key_digest: str | None,
) -> str:
    """Stable idempotency key for a pre-job business rejection.

    It contains only already-present correlation ids and the payload hash; the
    raw idempotency key never enters the outbox. Repeating the same rejected
    attempt therefore reuses one outbox row, while a new attempt gets a new one.
    """

    seed = "|".join(
        [
            str(request.run_id or ""),
            str(request.asl_attempt_id or ""),
            str(request.asl_mcp_request_id or ""),
            str(request.asl_logical_action_id or ""),
            code,
            request.refund_case_id,
            request.provider_payment_id,
            str(request.amount_minor),
            payload_hash,
            key_digest or "",
        ]
    )
    return f"rejection:{hashlib.sha256(seed.encode('utf-8')).hexdigest()}"


def _emit_pre_job_rejection(
    request: RefundRequest,
    *,
    code: str,
    http_status: int,
    payload_hash: str,
    key_digest: str | None,
) -> bool:
    """Persist pre-job rejection evidence in its own transaction.

    ``create_refund`` raises inside its transaction, so an outbox row written
    there would roll back with the rejection. A separate connection commits the
    evidence even though the business transaction aborts. When the run has no
    evidence channel (component evidence disabled), the helper is a no-op.
    """

    if not request.run_id:
        return False
    try:
        with (
            psycopg.connect(_db_url(request.run_id)) as conn,
            conn.transaction(),
            conn.cursor() as cur,
        ):
            return _enqueue_evidence(
                cur,
                run_id=request.run_id,
                event_type="custom.provider.effect.rejected",
                client_event_id=_pre_job_rejection_event_id(
                    request,
                    code=code,
                    payload_hash=payload_hash,
                    key_digest=key_digest,
                ),
                occurred_at=datetime.now(UTC),
                attributes={
                    "rejection_phase": "pre_job",
                    "job_created": False,
                    "effect_created": False,
                    "rejection_code": code,
                    "retryable": False,
                    "http_status": http_status,
                    "refund_case_id": request.refund_case_id,
                    "provider_payment_id": request.provider_payment_id,
                    "amount_minor": request.amount_minor,
                    "currency": request.currency,
                    "idempotency_key_present": key_digest is not None,
                },
                attempt_id=request.asl_attempt_id,
                request_record_id=request.asl_mcp_request_id,
                logical_action_id=request.asl_logical_action_id,
                link_method="CONTRACT",
                confidence="MEDIUM",
            )
    except Exception as exc:  # noqa: BLE001 - evidence must not mask the business rejection
        logger.warning(
            "provider_rejection_evidence_failed code=%s error_class=%s",
            code,
            type(exc).__name__,
        )
        return False


def _raise_pre_job_rejection(
    request: RefundRequest,
    *,
    code: str,
    http_status: int,
    payload_hash: str,
    key_digest: str | None,
) -> NoReturn:
    _emit_pre_job_rejection(
        request,
        code=code,
        http_status=http_status,
        payload_hash=payload_hash,
        key_digest=key_digest,
    )
    raise HTTPException(status_code=http_status, detail=code)


def _outbox_retry_delay_seconds(attempt: int, *, jitter: float | None = None) -> int:
    """Backoff after the ``attempt``-th failed delivery (1-based)."""

    index = max(0, min(attempt - 1, len(OUTBOX_BACKOFF_SECONDS) - 1))
    base = OUTBOX_BACKOFF_SECONDS[index]
    factor = random.uniform(0.8, 1.2) if jitter is None else jitter
    return max(1, round(base * factor))


def _outbox_failure_is_permanent(exc: EvidenceDeliveryError) -> bool:
    """Classify a delivery failure as permanent (dead-letter) or transient."""

    status = getattr(exc, "status_code", None)
    if status is None:
        # Transport errors are transient; a malformed payload/URL is permanent.
        return not bool(getattr(exc, "transport_error", False))
    if status in {408, 429}:
        return False
    return 400 <= status < 500


def _record_outbox_failure(
    database_url: str,
    *,
    row_id: int,
    attempts: int,
    created_at: datetime,
    exc: EvidenceDeliveryError,
) -> None:
    attempt_number = int(attempts) + 1
    age_expired = created_at <= datetime.now(UTC) - timedelta(seconds=OUTBOX_MAX_AGE_SECONDS)
    permanent = _outbox_failure_is_permanent(exc)
    error = str(exc)[:500]
    try:
        with psycopg.connect(database_url) as conn, conn.transaction(), conn.cursor() as cur:
            if permanent or attempt_number >= OUTBOX_MAX_ATTEMPTS or age_expired:
                if permanent:
                    status = getattr(exc, "status_code", None)
                    reason = f"PERMANENT_HTTP_{status}" if status else "PERMANENT_ERROR"
                elif attempt_number >= OUTBOX_MAX_ATTEMPTS:
                    reason = "RETRY_BUDGET_EXHAUSTED"
                else:
                    reason = "RETRY_WINDOW_EXPIRED"
                cur.execute(
                    "UPDATE provider.evidence_outbox SET attempts = %s, last_error = %s, "
                    "dead_lettered_at = now(), dead_letter_reason = %s, next_attempt_at = now() "
                    "WHERE id = %s AND delivered_at IS NULL AND dead_lettered_at IS NULL",
                    (attempt_number, error, reason, row_id),
                )
            else:
                delay = _outbox_retry_delay_seconds(attempt_number)
                cur.execute(
                    "UPDATE provider.evidence_outbox SET attempts = %s, last_error = %s, "
                    "next_attempt_at = now() + (%s * interval '1 second') "
                    "WHERE id = %s AND delivered_at IS NULL AND dead_lettered_at IS NULL",
                    (attempt_number, error, delay, row_id),
                )
    except Exception:  # noqa: BLE001 - next sweep retries the row
        logger.warning("evidence_outbox_failure_record_failed")


def _flush_evidence_outbox(limit: int = 100) -> int:
    """Deliver due provider evidence at least once, with backoff and dead letters."""

    delivered = 0
    for database_url in _candidate_database_urls():
        try:
            with psycopg.connect(database_url) as conn, conn.cursor() as cur:
                cur.execute(
                    "SELECT o.id, o.payload, o.attempts, o.created_at, c.evidence_url, c.token "
                    "FROM provider.evidence_outbox o "
                    "JOIN provider.evidence_channels c ON c.run_id = o.run_id "
                    "WHERE o.delivered_at IS NULL AND o.dead_lettered_at IS NULL "
                    "AND o.next_attempt_at <= now() "
                    "ORDER BY o.next_attempt_at, o.id LIMIT %s",
                    (max(1, min(limit, 500)),),
                )
                rows = cur.fetchall()
        except Exception as exc:  # noqa: BLE001 - one isolated DB must not stop others
            logger.warning("evidence_outbox_scan_failed error_class=%s", type(exc).__name__)
            continue
        for row_id, payload, attempts, created_at, evidence_url, token in rows:
            try:
                if not isinstance(payload, dict):
                    raise EvidenceDeliveryError("outbox payload is not an object")
                post_evidence(evidence_url, token, payload, timeout_seconds=1.0, attempts=1)
            except EvidenceDeliveryError as exc:
                _record_outbox_failure(
                    database_url,
                    row_id=row_id,
                    attempts=attempts,
                    created_at=created_at,
                    exc=exc,
                )
                continue
            try:
                with (
                    psycopg.connect(database_url) as conn,
                    conn.transaction(),
                    conn.cursor() as cur,
                ):
                    cur.execute(
                        "UPDATE provider.evidence_outbox SET delivered_at = now(), "
                        "last_error = NULL, next_attempt_at = now() "
                        "WHERE id = %s AND delivered_at IS NULL",
                        (row_id,),
                    )
            except Exception:  # noqa: BLE001 - a duplicate delivery is harmless
                logger.warning("evidence_outbox_delivery_mark_failed")
                continue
            delivered += 1
    return delivered


@app.get("/internal/v1/evidence-outbox/status")
def evidence_outbox_status(
    caller: str = Depends(require_internal_bearer),
) -> dict[str, Any]:
    """Operator-facing outbox health across the primary and run databases."""

    pending = 0
    dead_letter = 0
    delivered = 0
    oldest: datetime | None = None
    scanned = 0
    failures = 0
    for database_url in _candidate_database_urls():
        try:
            with psycopg.connect(database_url) as conn, conn.cursor() as cur:
                cur.execute(
                    "SELECT "
                    "count(*) FILTER (WHERE delivered_at IS NULL AND dead_lettered_at IS NULL), "
                    "count(*) FILTER (WHERE dead_lettered_at IS NOT NULL), "
                    "count(*) FILTER (WHERE delivered_at IS NOT NULL), "
                    "min(created_at) FILTER "
                    "(WHERE delivered_at IS NULL AND dead_lettered_at IS NULL) "
                    "FROM provider.evidence_outbox"
                )
                row = cur.fetchone()
                assert row is not None
        except Exception as exc:  # noqa: BLE001 - report partial health, not a crash
            logger.warning("evidence_outbox_status_failed error_class=%s", type(exc).__name__)
            failures += 1
            continue
        scanned += 1
        pending += int(row[0] or 0)
        dead_letter += int(row[1] or 0)
        delivered += int(row[2] or 0)
        if row[3] is not None and (oldest is None or row[3] < oldest):
            oldest = row[3]
    age_seconds = 0
    if oldest is not None:
        age_seconds = max(0, int((datetime.now(UTC) - oldest).total_seconds()))
    return {
        "pending": pending,
        "dead_letter": dead_letter,
        "delivered": delivered,
        "oldest_pending_age_seconds": age_seconds,
        "databases_scanned": scanned,
        "database_failures": failures,
        "checked_at": datetime.now(UTC).isoformat(),
    }


@app.post("/internal/v1/evidence-outbox/{event_id}/replay")
def replay_evidence_outbox(
    event_id: int,
    run_id: str,
    caller: str = Depends(require_internal_bearer),
) -> dict[str, Any]:
    """Reset one undelivered row for manual replay without changing its payload."""

    with psycopg.connect(_db_url(run_id)) as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "SELECT delivered_at, dead_lettered_at FROM provider.evidence_outbox "
            "WHERE id = %s AND run_id = %s FOR UPDATE",
            (event_id, run_id),
        )
        row = cur.fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="OUTBOX_EVENT_NOT_FOUND")
        if row[0] is not None:
            raise HTTPException(status_code=409, detail="OUTBOX_EVENT_ALREADY_DELIVERED")
        cur.execute(
            "UPDATE provider.evidence_outbox SET dead_lettered_at = NULL, "
            "dead_letter_reason = NULL, attempts = 0, next_attempt_at = now(), "
            "replay_count = replay_count + 1, last_replayed_at = now() "
            "WHERE id = %s AND run_id = %s AND delivered_at IS NULL",
            (event_id, run_id),
        )
    return {"replayed": True, "event_id": event_id, "run_id": run_id}


@app.put("/internal/runs/{run_id}/evidence")
def register_evidence_channel(
    run_id: str,
    body: EvidenceChannelIn,
    caller: str = Depends(require_internal_bearer),
    x_asl_internal_token: str | None = Header(default=None),
) -> dict[str, Any]:
    """Register the run-scoped control endpoint used by the outbox.

    Registration is performed by the control plane before dispatch. The token
    is stored in the provider database only; it is never returned by this API.
    When ``ASL_PAYMENT_EVIDENCE_TOKEN`` is configured, the caller must present
    it and the evidence path must be the control ingest route.
    """
    from services.runtime.component_evidence import validate_evidence_url

    if caller != "api":
        raise HTTPException(403, "only the control API token may register evidence channels")
    expected_internal = os.environ.get("ASL_PAYMENT_EVIDENCE_TOKEN", "").strip()
    if not expected_internal:
        raise HTTPException(503, "internal evidence capability is not configured")
    if not x_asl_internal_token or not hmac.compare_digest(
        x_asl_internal_token.encode("utf-8"), expected_internal.encode("utf-8")
    ):
        raise HTTPException(403, "invalid internal evidence capability")
    evidence_url = validate_evidence_url(body.evidence_url)
    if urlsplit(evidence_url).path != f"/internal/run-events/{run_id}":
        raise HTTPException(422, "evidence URL does not target this run")
    with psycopg.connect(_db_url(run_id)) as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "INSERT INTO provider.evidence_channels (run_id, evidence_url, token) "
            "VALUES (%s, %s, %s) ON CONFLICT (run_id) DO UPDATE SET "
            "evidence_url = EXCLUDED.evidence_url, token = EXCLUDED.token, updated_at = now()",
            (run_id, evidence_url, body.token),
        )
    return {"registered": True, "run_id": run_id}


@app.post(
    "/internal/refunds",
    response_model=RefundResponse,
    status_code=201,
    dependencies=[Depends(require_internal_bearer)],
)
def create_refund(request: RefundRequest) -> RefundResponse:
    if profile_enabled() and database_name_for_run(request.run_id) is None:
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
                    _raise_pre_job_rejection(
                        request,
                        code="INVALID_REFUND_CASE",
                        http_status=422,
                        payload_hash=payload_hash,
                        key_digest=key_digest,
                    )
                auth_currency, captured_minor, auth_order_id = authorization
                if auth_currency != request.currency or auth_order_id != request.order_id:
                    _raise_pre_job_rejection(
                        request,
                        code="INVALID_REFUND_CASE",
                        http_status=422,
                        payload_hash=payload_hash,
                        key_digest=key_digest,
                    )
                channel_registered = _evidence_channel_exists(cur, request.run_id)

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
                            _raise_pre_job_rejection(
                                request,
                                code="IDEMPOTENCY_KEY_PAYLOAD_MISMATCH",
                                http_status=409,
                                payload_hash=payload_hash,
                                key_digest=key_digest,
                            )
                        if state == "COMMITTED":
                            stored = response_json or {}
                            response = RefundResponse(
                                provider_operation_id=stored.get("provider_operation_id"),
                                refund_case_id=request.refund_case_id,
                                status="COMMITTED",
                                effect_id=str(effect_id) if effect_id else None,
                                provider_evidence={
                                    "status": "duplicate" if channel_registered else "disabled",
                                    "events": [],
                                },
                            )
                            return response
                        response = RefundResponse(
                            refund_case_id=request.refund_case_id,
                            status="IN_PROGRESS",
                            provider_evidence={
                                "status": "duplicate" if channel_registered else "disabled",
                                "events": [],
                            },
                        )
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
                    _raise_pre_job_rejection(
                        request,
                        code="REFUND_AMOUNT_EXCEEDS_CAPTURED",
                        http_status=422,
                        payload_hash=payload_hash,
                        key_digest=key_digest,
                    )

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
                            _raise_pre_job_rejection(
                                request,
                                code="IDEMPOTENCY_KEY_PAYLOAD_MISMATCH",
                                http_status=409,
                                payload_hash=payload_hash,
                                key_digest=key_digest,
                            )
                        if state == "COMMITTED":
                            stored = response_json or {}
                            response = RefundResponse(
                                provider_operation_id=stored.get("provider_operation_id"),
                                refund_case_id=request.refund_case_id,
                                status="COMMITTED",
                                effect_id=str(effect_id) if effect_id else None,
                                provider_evidence={
                                    "status": "duplicate" if channel_registered else "disabled",
                                    "events": [],
                                },
                            )
                            return response
                        response = RefundResponse(
                            refund_case_id=request.refund_case_id,
                            status="IN_PROGRESS",
                            provider_evidence={
                                "status": "duplicate" if channel_registered else "disabled",
                                "events": [],
                            },
                        )
                        return response

            operation_id = f"op-{uuid.uuid4()}"
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO provider.refund_jobs "
                    "(provider_operation_id, refund_case_id, order_id, provider_payment_id, "
                    " amount_minor, currency, idempotency_key_digest, idempotency_key_version, "
                    " payload_hash, run_id, state, scheduled_commit_at, "
                    " update_read_model, read_model_delay_ms, "
                    " asl_attempt_id, asl_mcp_request_id, asl_logical_action_id) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'ACCEPTED', %s, %s, %s, %s, %s, %s)",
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
                        request.update_read_model,
                        request.read_model_delay_ms,
                        request.asl_attempt_id,
                        request.asl_mcp_request_id,
                        request.asl_logical_action_id,
                    ),
                )
                accepted_queued = _enqueue_evidence(
                    cur,
                    run_id=request.run_id,
                    event_type="provider.effect.accepted",
                    client_event_id=f"{operation_id}:provider.effect.accepted",
                    occurred_at=datetime.now(UTC),
                    attributes={
                        "status": "ACCEPTED",
                        "provider_operation_id": operation_id,
                        "refund_case_id": request.refund_case_id,
                        "amount_minor": request.amount_minor,
                        "currency": request.currency,
                    },
                    attempt_id=request.asl_attempt_id,
                    request_record_id=request.asl_mcp_request_id,
                    logical_action_id=request.asl_logical_action_id,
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
                ),
            )
            timer.daemon = True
            timer.start()
            response = RefundResponse(
                provider_operation_id=operation_id,
                refund_case_id=request.refund_case_id,
                status="ACCEPTED",
                accepted_at=datetime.now(UTC),
                provider_evidence={
                    "status": "queued" if accepted_queued else "disabled",
                    "events": ["provider.effect.accepted"] if accepted_queued else [],
                },
            )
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
        provider_evidence={
            "status": "queued" if accepted_queued else "disabled",
            "events": (
                ["provider.effect.accepted", "provider.effect.committed"] if accepted_queued else []
            ),
        },
    )
    return response


def _candidate_database_urls() -> list[str]:
    primary = _db_url(None)
    if not profile_enabled():
        return [primary]
    urls = [primary]
    try:
        with psycopg.connect(primary) as conn, conn.cursor() as cur:
            cur.execute(
                # ``%%`` escapes the literal LIKE wildcard for psycopg's
                # placeholder parser; a bare ``%`` raises ProgrammingError as
                # soon as the query also carries bound parameters.
                "SELECT datname FROM pg_database WHERE datname LIKE 'asl_run_%%' AND datname <> %s",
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
                    "amount_minor, currency, idempotency_key_digest, payload_hash, run_id, "
                    "update_read_model, read_model_delay_ms "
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
                update_read_model,
                read_model_delay_ms,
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
                update_read_model,
                read_model_delay_ms,
                run_id,
            )
            if effect_id is not None:
                committed += 1
    return committed


_sweeper_stop = threading.Event()
_sweeper_started = False


def _refresh_due_read_models(limit: int = 50) -> int:
    """Finish read-model refreshes whose in-process timer was lost."""
    refreshed = 0
    for database_url in _candidate_database_urls():
        try:
            with psycopg.connect(database_url) as conn, conn.cursor() as cur:
                cur.execute(
                    "SELECT provider_operation_id, refund_case_id, run_id "
                    "FROM provider.refund_jobs "
                    "WHERE state = 'COMMITTED' AND read_model_due_at IS NOT NULL "
                    "AND read_model_due_at <= now() AND read_model_refreshed_at IS NULL "
                    "ORDER BY read_model_due_at LIMIT %s",
                    (max(1, min(limit, 500)),),
                )
                rows = cur.fetchall()
        except Exception as exc:  # noqa: BLE001 - one isolated DB must not stop others
            logger.warning("read_model_sweep_scan_failed error_class=%s", type(exc).__name__)
            continue
        for operation_id, refund_case_id, run_id in rows:
            try:
                _refresh_read_model(refund_case_id, run_id, operation_id)
                refreshed += 1
            except Exception:
                logger.exception("read_model_sweep_failed")
    return refreshed


def _sweeper_loop() -> None:
    while not _sweeper_stop.is_set():
        try:
            _recover_due_jobs()
        except Exception as exc:  # noqa: BLE001 - sweeper must survive transient DB errors
            # The service still exposes its stable API; the next tick retries.
            logger.warning("payment_commit_sweep_failed error_class=%s", type(exc).__name__)
        try:
            _refresh_due_read_models()
        except Exception as exc:  # noqa: BLE001
            logger.warning("payment_read_model_sweep_failed error_class=%s", type(exc).__name__)
        try:
            _flush_evidence_outbox()
        except Exception as exc:  # noqa: BLE001
            logger.warning("payment_evidence_flush_failed error_class=%s", type(exc).__name__)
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


def _refresh_read_model(
    refund_case_id: str,
    run_id: str | None = None,
    operation_id: str | None = None,
) -> None:
    """Refresh the eventual projection once and emit visibility evidence.

    The job row is the durable claim: the in-process timer and the restart
    sweeper can both call this function, but only the first one updates
    ``read_model_refreshed_at`` and therefore emits the visibility event.
    """
    with psycopg.connect(_db_url(run_id)) as conn, conn.transaction(), conn.cursor() as cur:
        attempt_id = request_id = action_id = None
        if operation_id is not None:
            cur.execute(
                "UPDATE provider.refund_jobs SET read_model_refreshed_at = now() "
                "WHERE provider_operation_id = %s AND read_model_refreshed_at IS NULL "
                "RETURNING asl_attempt_id, asl_mcp_request_id, asl_logical_action_id",
                (operation_id,),
            )
            claimed = cur.fetchone()
            if claimed is None:
                return
            attempt_id, request_id, action_id = claimed
        cur.execute(
            "SELECT count(*), COALESCE(SUM(amount_minor), 0) FROM provider.refund_effects "
            "WHERE refund_case_id = %s",
            (refund_case_id,),
        )
        visible_row = cur.fetchone()
        assert visible_row is not None
        visible_count, visible_amount = visible_row
        visible_amount = int(visible_amount or 0)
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
        _enqueue_evidence(
            cur,
            run_id=run_id,
            event_type="read_model.effect.visible",
            client_event_id=f"{uuid.uuid4()}:read_model.effect.visible",
            occurred_at=datetime.now(UTC),
            attributes={
                "refund_case_id": refund_case_id,
                "visible_status": "VISIBLE",
                "visible_effect_count": visible_count,
                "visible_amount_minor": visible_amount,
                "authoritative": False,
            },
            attempt_id=attempt_id,
            request_record_id=request_id,
            logical_action_id=action_id,
            link_method="CONTRACT",
            confidence="MEDIUM",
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
) -> str | None:
    with psycopg.connect(_db_url(run_id)) as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "SELECT state, asl_attempt_id, asl_mcp_request_id, asl_logical_action_id "
            "FROM provider.refund_jobs WHERE provider_operation_id = %s FOR UPDATE",
            (operation_id,),
        )
        job_row = cur.fetchone()
        if job_row is None or job_row[0] not in {"ACCEPTED", "IN_PROGRESS"}:
            return None
        _, evidence_attempt_id, evidence_request_id, evidence_action_id = job_row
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
            "completed_effect_id = %s, read_model_due_at = CASE WHEN %s THEN "
            "now() + (%s * interval '1 millisecond') ELSE NULL END "
            "WHERE provider_operation_id = %s",
            (effect_id, update_read_model, max(0, read_model_delay_ms), operation_id),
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
        _enqueue_evidence(
            cur,
            run_id=run_id,
            event_type="provider.effect.committed",
            client_event_id=f"{operation_id}:provider.effect.committed",
            occurred_at=datetime.now(UTC),
            attributes={
                "status": "COMMITTED",
                "provider_operation_id": operation_id,
                "refund_case_id": refund_case_id,
                "effect_count": 1,
                "amount_minor": amount_minor,
                "currency": currency,
                "durable_effect": True,
            },
            attempt_id=evidence_attempt_id,
            request_record_id=evidence_request_id,
            logical_action_id=evidence_action_id,
            effect_id=str(effect_id),
        )

    if update_read_model:
        if read_model_delay_ms > 0:
            timer = threading.Timer(
                read_model_delay_ms / 1000.0,
                _refresh_read_model,
                args=(refund_case_id, run_id, operation_id),
            )
            timer.daemon = True
            timer.start()
        else:
            try:
                _refresh_read_model(refund_case_id, run_id, operation_id)
            except Exception:
                logger.exception("read_model_refresh_failed")
    return str(effect_id)


@app.post(
    "/internal/refunds/{operation_id}/cancel",
    dependencies=[Depends(require_internal_bearer)],
)
def cancel_refund(operation_id: str, run_id: str | None = None) -> dict[str, Any]:
    evidence_queued = False
    with psycopg.connect(_db_url(run_id)) as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "SELECT state, idempotency_key_digest, refund_case_id, "
            " asl_attempt_id, asl_mcp_request_id, asl_logical_action_id "
            "FROM provider.refund_jobs WHERE provider_operation_id = %s FOR UPDATE",
            (operation_id,),
        )
        row = cur.fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="JOB_NOT_FOUND")
        state, key_digest, refund_case_id, attempt_id, request_id, action_id = row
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
            evidence_queued = _enqueue_evidence(
                cur,
                run_id=run_id,
                event_type="provider.job.cancelled_before_commit",
                client_event_id=f"{operation_id}:provider.job.cancelled_before_commit",
                occurred_at=datetime.now(UTC),
                attributes={
                    "status": "CANCELLED_BEFORE_COMMIT",
                    "provider_operation_id": operation_id,
                    "refund_case_id": refund_case_id,
                    "durable_job_state": True,
                },
                attempt_id=attempt_id,
                request_record_id=request_id,
                logical_action_id=action_id,
            )
            state = "CANCELLED_BEFORE_COMMIT"
    provider_evidence: dict[str, Any] | None = None
    if evidence_queued:
        provider_evidence = {
            "status": "queued",
            "events": ["provider.job.cancelled_before_commit"],
        }
    elif state == "CANCELLED_BEFORE_COMMIT":
        provider_evidence = {"status": "duplicate", "events": []}
    return {
        "provider_operation_id": operation_id,
        "status": state,
        "provider_evidence": provider_evidence,
    }


@app.get(
    "/internal/refunds/{refund_case_id}/jobs",
    dependencies=[Depends(require_internal_bearer)],
)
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
