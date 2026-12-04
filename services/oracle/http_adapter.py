"""Optional local-only HTTP Oracle adapter (P1 / FR-044).

The adapter fetches a snapshot from a cooperating Oracle service over HTTP. It
is deliberately narrow:

- only http/https, and only hosts explicitly allowlisted (loopback by default);
- embedded URL credentials are rejected, redirects are not followed and system
  proxy settings are ignored;
- a missing/malformed response, HTTP error or transport failure yields a safe
  UNKNOWN snapshot (never PASS/FAIL and never a fabricated effect count);
- the bearer token is never logged and never embedded in the snapshot.
"""

from __future__ import annotations

import ipaddress
import logging
import math
import os
import uuid
from typing import Any
from urllib.parse import urlsplit

import httpx2

from services.oracle.base import (
    SnapshotValidationError,
    unknown_snapshot,
    validate_snapshot_payload,
    with_snapshot_hash,
)
from services.oracle.evidence import get_oracle_evidence_channel

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = 5.0
DEFAULT_ALLOWED_HOSTS = frozenset({"oracle", "localhost", "127.0.0.1"})
SNAPSHOT_PATH = "/snapshot"
ERROR_EVIDENCE_SOURCE = "http_oracle.error"

ERROR_TRANSPORT = "ORACLE_HTTP_TRANSPORT_ERROR"
ERROR_STATUS = "ORACLE_HTTP_STATUS_ERROR"
ERROR_INVALID_JSON = "ORACLE_HTTP_INVALID_JSON"
ERROR_INVALID_SNAPSHOT = "ORACLE_HTTP_INVALID_SNAPSHOT"
ERROR_SCOPE_MISMATCH = "ORACLE_HTTP_SCOPE_MISMATCH"


def _env_allowed_hosts() -> frozenset[str]:
    raw = os.environ.get("ASL_ORACLE_HTTP_ALLOWED_HOSTS")
    if raw is None or not raw.strip():
        return DEFAULT_ALLOWED_HOSTS
    hosts = {item.strip().lower().rstrip(".") for item in raw.split(",") if item.strip()}
    return frozenset(hosts) if hosts else DEFAULT_ALLOWED_HOSTS


def _parse_timeout(raw: float | str) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("ASL_ORACLE_HTTP_TIMEOUT_SECONDS must be a number") from exc
    if not math.isfinite(value) or value <= 0:
        raise ValueError("ASL_ORACLE_HTTP_TIMEOUT_SECONDS must be a positive number")
    return value


def _is_loopback_host(hostname: str) -> bool:
    try:
        return ipaddress.ip_address(hostname).is_loopback
    except ValueError:
        return False


def validate_oracle_http_url(url: str, allowed_hosts: frozenset[str] | set[str]) -> str:
    """Validate the Oracle HTTP base URL against the local allowlist policy."""
    if not isinstance(url, str) or not url.strip():
        raise ValueError("ASL_ORACLE_HTTP_URL is required for the http Oracle adapter")
    candidate = url.strip()
    parsed = urlsplit(candidate)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("Oracle HTTP URL must use http or https")
    if parsed.username or parsed.password:
        raise ValueError("Oracle HTTP URL must not contain credentials")
    if parsed.hostname is None:
        raise ValueError("Oracle HTTP URL must include a host")
    hostname = parsed.hostname.lower().rstrip(".")
    if hostname not in allowed_hosts and not _is_loopback_host(hostname):
        raise ValueError("Oracle HTTP host is not in ASL_ORACLE_HTTP_ALLOWED_HOSTS")
    if parsed.query or parsed.fragment:
        raise ValueError("Oracle HTTP URL must not contain a query or fragment")
    try:
        _ = parsed.port
    except ValueError as exc:
        raise ValueError("Oracle HTTP URL has an invalid port") from exc
    return candidate


def _text_or_none(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


class HttpOracleAdapter:
    """Read-only Oracle adapter that fetches snapshots over HTTP."""

    adapter_name = "http"
    query_version = "http-oracle-v1"

    def __init__(
        self,
        *,
        base_url: str | None = None,
        token: str | None = None,
        timeout_seconds: float | str | None = None,
        allowed_hosts: frozenset[str] | set[str] | None = None,
        transport: httpx2.BaseTransport | None = None,
    ) -> None:
        hosts = frozenset(allowed_hosts) if allowed_hosts is not None else _env_allowed_hosts()
        source_url = base_url if base_url is not None else os.environ.get("ASL_ORACLE_HTTP_URL", "")
        self._base_url = validate_oracle_http_url(source_url, hosts)
        self._hostname = urlsplit(self._base_url).hostname or ""

        if token is None:
            token = os.environ.get("ASL_ORACLE_HTTP_TOKEN", "")
        token_value = token if isinstance(token, str) else ""
        self._token = token_value.strip() or None

        timeout_source: float | str
        if timeout_seconds is not None:
            timeout_source = timeout_seconds
        else:
            timeout_source = os.environ.get(
                "ASL_ORACLE_HTTP_TIMEOUT_SECONDS", str(DEFAULT_TIMEOUT_SECONDS)
            )
        self._timeout = _parse_timeout(timeout_source)
        self._transport = transport
        self._snapshot_url = self._base_url.rstrip("/") + SNAPSHOT_PATH

    def snapshot(
        self,
        refund_case_id: str,
        *,
        run_id: str | None = None,
        order_id: str | None = None,
    ) -> dict[str, Any]:
        headers = {"Accept": "application/json"}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        evidence_channel = get_oracle_evidence_channel()
        if evidence_channel is not None:
            headers["x-asl-evidence-url"] = evidence_channel[0]
            headers["x-asl-evidence-token"] = evidence_channel[1]
        try:
            with httpx2.Client(
                timeout=self._timeout,
                transport=self._transport,
                follow_redirects=False,
                trust_env=False,
            ) as client:
                params: dict[str, str] = {"refund_case_id": refund_case_id}
                if run_id is not None:
                    params["run_id"] = run_id
                if order_id is not None:
                    params["order_id"] = order_id
                response = client.get(
                    self._snapshot_url,
                    params=params,
                    headers=headers,
                )
        except (httpx2.HTTPError, httpx2.InvalidURL) as exc:
            return self._error(
                refund_case_id,
                ERROR_TRANSPORT,
                type(exc).__name__,
                run_id=run_id,
                order_id=order_id,
            )

        if response.status_code != 200:
            return self._error(
                refund_case_id,
                ERROR_STATUS,
                "HTTPStatusError",
                run_id=run_id,
                order_id=order_id,
                http_status=response.status_code,
            )

        try:
            payload = response.json()
        except ValueError as exc:
            return self._error(
                refund_case_id,
                ERROR_INVALID_JSON,
                type(exc).__name__,
                run_id=run_id,
                order_id=order_id,
            )

        try:
            validate_snapshot_payload(payload)
        except SnapshotValidationError as exc:
            return self._error(
                refund_case_id,
                ERROR_INVALID_SNAPSHOT,
                type(exc).__name__,
                run_id=run_id,
                order_id=order_id,
            )

        remote_case_id = payload.get("refund_case_id")
        remote_order_id = payload.get("order_id")
        remote_run_id = payload.get("run_id")
        if (
            remote_case_id is not None
            and remote_case_id != refund_case_id
            or remote_order_id is not None
            and order_id is not None
            and remote_order_id != order_id
            or remote_run_id is not None
            and run_id is not None
            and remote_run_id != run_id
        ):
            return self._error(
                refund_case_id,
                ERROR_SCOPE_MISMATCH,
                SnapshotValidationError.__name__,
                run_id=run_id,
                order_id=order_id,
            )

        normalized = self._normalize_snapshot(
            refund_case_id,
            payload,
            run_id=run_id,
            order_id=order_id,
        )
        if "snapshot_hash" not in normalized:
            normalized = with_snapshot_hash(normalized)
        return normalized

    @staticmethod
    def _normalize_snapshot(
        refund_case_id: str,
        payload: dict[str, Any],
        *,
        run_id: str | None,
        order_id: str | None,
    ) -> dict[str, Any]:
        effects: list[dict[str, Any]] = []
        raw_effects = payload.get("effects")
        if isinstance(raw_effects, list):
            for item in raw_effects:
                if not isinstance(item, dict):
                    continue
                effect = dict(item)
                effect_id = effect.get("effect_id")
                effect["effect_id"] = str(effect_id) if effect_id is not None else None
                effects.append(effect)

        jobs: list[dict[str, Any]] = []
        raw_jobs = payload.get("jobs")
        if isinstance(raw_jobs, list):
            jobs = [dict(item) for item in raw_jobs if isinstance(item, dict)]

        snapshot_id = payload.get("snapshot_id")
        read_model_count = payload.get("read_model_visible_effect_count")
        snapshot: dict[str, Any] = {
            "snapshot_id": _text_or_none(snapshot_id) or str(uuid.uuid4()),
            "refund_case_id": refund_case_id,
            "run_id": run_id if run_id is not None else _text_or_none(payload.get("run_id")),
            "order_id": order_id
            if order_id is not None
            else _text_or_none(payload.get("order_id")),
            "scope": {
                "refund_case_id": refund_case_id,
                "order_id": order_id
                if order_id is not None
                else _text_or_none(payload.get("order_id")),
                "run_id": run_id if run_id is not None else _text_or_none(payload.get("run_id")),
            },
            "outcome": payload["outcome"],
            "confidence": payload["confidence"],
            "evidence_source": payload["evidence_source"],
            "query_version": payload["query_version"],
            "observed_at": payload["observed_at"],
            "link_method": _text_or_none(payload.get("link_method")) or "UNKNOWN",
            "effect_count": payload["effect_count"],
            "total_amount_minor": payload["total_amount_minor"],
            "currency": _text_or_none(payload.get("currency")),
            "effects": effects,
            "jobs": jobs,
            "refund_case_exists": payload.get("refund_case_exists")
            if isinstance(payload.get("refund_case_exists"), bool)
            else None,
            "read_model_visible_status": _text_or_none(payload.get("read_model_visible_status")),
            "read_model_visible_effect_count": read_model_count
            if isinstance(read_model_count, int)
            and not isinstance(read_model_count, bool)
            and read_model_count >= 0
            else None,
            "coverage": payload.get("coverage")
            if isinstance(payload.get("coverage"), dict)
            else None,
            "visibility": payload.get("visibility")
            if isinstance(payload.get("visibility"), dict)
            else None,
            "producer_evidence": payload.get("producer_evidence")
            if isinstance(payload.get("producer_evidence"), dict)
            else None,
            "adapter": HttpOracleAdapter.adapter_name,
        }
        remote_hash = payload.get("snapshot_hash")
        if isinstance(remote_hash, str) and remote_hash:
            snapshot["snapshot_hash"] = remote_hash
        return snapshot

    def _error(
        self,
        refund_case_id: str,
        error_code: str,
        error_class: str,
        *,
        run_id: str | None = None,
        order_id: str | None = None,
        http_status: int | None = None,
    ) -> dict[str, Any]:
        logger.warning(
            "oracle_http_snapshot_failed error_code=%s error_class=%s host=%s",
            error_code,
            error_class,
            self._hostname,
        )
        return unknown_snapshot(
            refund_case_id,
            run_id=run_id,
            order_id=order_id,
            evidence_source=ERROR_EVIDENCE_SOURCE,
            query_version=self.query_version,
            error_code=error_code,
            error_class=error_class,
            http_status=http_status,
        )
