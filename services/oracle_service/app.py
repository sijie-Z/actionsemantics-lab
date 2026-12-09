"""Local-only HTTP wrapper around the read-only PostgreSQL Oracle (NFR-002).

The API/worker container talks to this service over the internal Compose
network. Only this process receives ``ORACLE_DATABASE_URL``; the database
credential never appears in the API/worker environment, an HTTP response or a
log line.

Endpoints:
- ``GET /health``: unauthenticated liveness probe;
- ``GET /snapshot``: scoped read-only snapshot, optionally protected by a
  bearer token from ``ASL_ORACLE_SERVICE_TOKEN``.
"""

from __future__ import annotations

import hmac
import logging
import os
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response

from services.oracle.base import OracleAdapter
from services.oracle.reader import PostgresOracleAdapter
from services.runtime.component_evidence import EvidenceDeliveryError, post_evidence
from services.security.log_redaction import install as install_log_redaction

logger = logging.getLogger(__name__)

install_log_redaction()

SERVICE_NAME = "oracle"
SERVICE_VERSION = "0.2.0"
UNAUTHORIZED_MESSAGE = "missing or invalid bearer token"
UNAVAILABLE_CODE = "ORACLE_UNAVAILABLE"
UNAVAILABLE_MESSAGE = "oracle snapshot unavailable"

# Evidence delivery happens inside GET /snapshot, and the worker's HTTP
# adapter waits 5s for that response. Keep the two evidence posts well below
# that budget: a slow control API must degrade to "failed" (the worker then
# appends a labelled fallback), never turn a valid snapshot into a timeout.
EVIDENCE_BUDGET_SECONDS = 2.0

AdapterFactory = Callable[[], OracleAdapter]


def _resolve_service_token(service_token: str | None) -> str | None:
    """Return the configured token, or ``None`` when auth is unconfigured."""
    if service_token is None:
        service_token = os.environ.get("ASL_ORACLE_SERVICE_TOKEN", "")
    return service_token.strip() or None


def _allow_insecure_oracle() -> bool:
    """Explicit loopback-only escape hatch; never enabled by default."""
    return os.environ.get("ASL_ORACLE_ALLOW_INSECURE", "").strip().lower() == "1"


def _emit_oracle_evidence(
    snapshot: dict[str, Any],
    *,
    evidence_url: str,
    evidence_token: str,
) -> dict[str, Any]:
    """Append oracle.snapshot.completed and oracle.outcome.classified.

    The Oracle service performs no business writes; this only reports the
    scoped query it just executed. Delivery failure is returned to the caller
    and never turns a valid snapshot into an error.
    """
    snapshot_id = str(snapshot.get("snapshot_id") or uuid.uuid4())
    occurred_at = snapshot.get("observed_at")
    if not isinstance(occurred_at, str) or not occurred_at:
        occurred_at = datetime.now(UTC).isoformat()
    base_attributes = {
        "snapshot_id": snapshot_id,
        "snapshot_hash": snapshot.get("snapshot_hash"),
        "refund_case_id": snapshot.get("refund_case_id"),
        "run_id": snapshot.get("run_id"),
        "outcome": snapshot.get("outcome"),
        "confidence": snapshot.get("confidence"),
        "evidence_source": snapshot.get("evidence_source"),
        "query_version": snapshot.get("query_version"),
        "effect_count": snapshot.get("effect_count"),
        "total_amount_minor": snapshot.get("total_amount_minor"),
        "coverage": snapshot.get("coverage"),
        "visibility": snapshot.get("visibility"),
    }
    link_method = str(snapshot.get("link_method") or "UNKNOWN").upper()
    if link_method not in {"EXPLICIT", "CONTRACT", "HEURISTIC", "UNKNOWN"}:
        link_method = "UNKNOWN"
    confidence = str(snapshot.get("confidence") or "UNKNOWN").upper()
    if confidence not in {"HIGH", "MEDIUM", "LOW", "UNKNOWN"}:
        confidence = "UNKNOWN"
    events = [
        ("oracle.snapshot.completed", base_attributes),
        (
            "oracle.outcome.classified",
            {
                "outcome": snapshot.get("outcome"),
                "confidence": snapshot.get("confidence"),
                "link_method": snapshot.get("link_method"),
                "evidence_level": snapshot.get("confidence"),
            },
        ),
    ]
    results: list[dict[str, Any]] = []
    deadline = time.monotonic() + EVIDENCE_BUDGET_SECONDS
    for event_type, attributes in events:
        payload = {
            "event_type": event_type,
            "client_event_id": f"{snapshot_id}:{event_type}",
            "occurred_at": occurred_at,
            "attempt_origin": "UNKNOWN",
            "protocol_revision": "2026-07-28",
            "link_method": link_method,
            "confidence": confidence,
            "attributes": attributes,
        }
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            results.append(
                {
                    "event_type": event_type,
                    "accepted": False,
                    "error": "evidence_budget_exhausted",
                }
            )
            continue
        try:
            body = post_evidence(
                evidence_url,
                evidence_token,
                payload,
                timeout_seconds=min(1.0, max(0.1, remaining)),
                attempts=1,
            )
        except EvidenceDeliveryError as exc:
            results.append({"event_type": event_type, "accepted": False, "error": str(exc)[:100]})
            continue
        results.append(
            {
                "event_type": event_type,
                "accepted": True,
                "duplicate": bool(body.get("duplicate")),
            }
        )
    accepted = all(item["accepted"] for item in results)
    duplicate = all(item.get("duplicate") for item in results)
    return {
        "status": "duplicate" if duplicate and accepted else ("appended" if accepted else "failed"),
        "events": results,
    }


def build_oracle_app(
    *,
    service_token: str | None = None,
    adapter_factory: AdapterFactory | None = None,
) -> FastAPI:
    """Build the Oracle HTTP app.

    ``service_token`` defaults to ``ASL_ORACLE_SERVICE_TOKEN``. An empty or
    blank value fails closed unless ``ASL_ORACLE_ALLOW_INSECURE=1`` is set
    explicitly for loopback-only development. Tests may inject an adapter
    factory without changing the database environment.
    """
    expected_token = _resolve_service_token(service_token)
    allow_insecure = _allow_insecure_oracle()
    make_adapter: AdapterFactory = adapter_factory or PostgresOracleAdapter

    app = FastAPI(
        title="ActionSemantics Lab Oracle Service",
        version=SERVICE_VERSION,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    async def require_bearer(authorization: str | None = Header(default=None)) -> None:
        if expected_token is None:
            if allow_insecure:
                return
            raise HTTPException(503, "ORACLE_AUTH_NOT_CONFIGURED")
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(401, UNAUTHORIZED_MESSAGE)
        supplied = authorization.removeprefix("Bearer ").strip()
        if not hmac.compare_digest(supplied.encode("utf-8"), expected_token.encode("utf-8")):
            raise HTTPException(401, UNAUTHORIZED_MESSAGE)

    @app.exception_handler(HTTPException)
    async def _http_error(_request: Request, exc: HTTPException) -> JSONResponse:
        headers = dict(exc.headers or {})
        if exc.status_code == 401:
            headers.setdefault("WWW-Authenticate", "Bearer")
        code = (
            "UNAUTHORIZED"
            if exc.status_code == 401
            else (
                "ORACLE_AUTH_NOT_CONFIGURED"
                if exc.detail == "ORACLE_AUTH_NOT_CONFIGURED"
                else str(exc.status_code)
            )
        )
        return JSONResponse(
            {"code": code, "message": str(exc.detail)},
            status_code=exc.status_code,
            headers=headers,
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_request: Request, _exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            {"code": "VALIDATION_ERROR", "message": "request validation failed"},
            status_code=422,
        )

    @app.middleware("http")
    async def _unexpected_error(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        try:
            return await call_next(request)
        except Exception as exc:  # noqa: BLE001 - stable 503, never leak exception text
            logger.error(
                "oracle_service_unexpected_error error_class=%s path=%s",
                type(exc).__name__,
                request.url.path,
            )
            return JSONResponse(
                {"code": UNAVAILABLE_CODE, "message": UNAVAILABLE_MESSAGE},
                status_code=503,
            )

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": SERVICE_NAME}

    @app.get("/snapshot")
    def snapshot_endpoint(
        refund_case_id: str = Query(min_length=1, max_length=200),
        run_id: str | None = Query(default=None, max_length=200),
        order_id: str | None = Query(default=None, max_length=200),
        x_asl_evidence_url: str | None = Header(default=None),
        x_asl_evidence_token: str | None = Header(default=None),
        _: None = Depends(require_bearer),
    ) -> JSONResponse:
        try:
            payload: dict[str, Any] = make_adapter().snapshot(
                refund_case_id,
                run_id=run_id,
                order_id=order_id,
            )
        except Exception as exc:  # noqa: BLE001 - return stable evidence-safe 503
            logger.error("oracle_snapshot_failed error_class=%s", type(exc).__name__)
            return JSONResponse(
                {"code": UNAVAILABLE_CODE, "message": UNAVAILABLE_MESSAGE},
                status_code=503,
            )
        if x_asl_evidence_url and x_asl_evidence_token:
            payload["producer_evidence"] = _emit_oracle_evidence(
                payload,
                evidence_url=x_asl_evidence_url,
                evidence_token=x_asl_evidence_token,
            )
        return JSONResponse(payload)

    return app


app = build_oracle_app()
