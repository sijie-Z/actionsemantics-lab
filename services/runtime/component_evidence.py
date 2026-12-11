"""Shared producer-evidence helpers.

Component evidence is deliberately small: a producer posts one event to a
run-scoped control endpoint with a run-scoped capability token and a
producer-generated idempotency key. These helpers keep token hashing, flag
parsing and URL validation identical across the MCP server, Payment Simulator
and Oracle service.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import os
import secrets
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx2

DEFAULT_CAPABILITY_TTL_SECONDS = 24 * 60 * 60
DEFAULT_EVIDENCE_ALLOWED_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "api"})
LEGACY_PAYMENT_TOKEN_ENV = "ASL_PAYMENT_INTERNAL_TOKEN"
ALLOW_LEGACY_PAYMENT_TOKEN_ENV = "ASL_ALLOW_LEGACY_PAYMENT_BEARER"


def legacy_payment_token_enabled() -> bool:
    """Return whether the shared legacy Payment Simulator bearer is allowed.

    The legacy token is disabled unless the operator explicitly opts in. This
    keeps Compose and new deployments on per-service tokens while still
    permitting a local-only compatibility window.
    """

    raw = os.environ.get(ALLOW_LEGACY_PAYMENT_TOKEN_ENV, "")
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def legacy_payment_token() -> str:
    if not legacy_payment_token_enabled():
        return ""
    return os.environ.get(LEGACY_PAYMENT_TOKEN_ENV, "").strip()


class EvidenceDeliveryError(RuntimeError):
    """Raised when a producer cannot deliver evidence to the control API.

    ``status_code`` is set for an HTTP response; ``transport_error`` marks
    network/timeout failures. Both are used by the outbox to distinguish a
    transient failure from a permanent one that should be dead-lettered.
    """

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        transport_error: bool = False,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.transport_error = transport_error


def env_flag(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def mint_component_token() -> str:
    return secrets.token_urlsafe(32)


def hash_component_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def verify_component_token(token: str, token_hash: str) -> bool:
    supplied = hash_component_token(token)
    return hmac.compare_digest(supplied.encode("utf-8"), token_hash.encode("utf-8"))


def capability_ttl_seconds() -> int:
    raw = os.environ.get("ASL_COMPONENT_CAPABILITY_TTL_SECONDS", "").strip()
    if not raw:
        return DEFAULT_CAPABILITY_TTL_SECONDS
    try:
        value = int(raw)
    except ValueError:
        return DEFAULT_CAPABILITY_TTL_SECONDS
    return max(60, min(value, 7 * 24 * 60 * 60))


def evidence_allowed_hosts() -> frozenset[str]:
    raw = os.environ.get("ASL_EVIDENCE_ALLOWED_HOSTS", "").strip()
    if not raw:
        return DEFAULT_EVIDENCE_ALLOWED_HOSTS
    hosts = {item.strip().lower().rstrip(".") for item in raw.split(",") if item.strip()}
    return frozenset(hosts) if hosts else DEFAULT_EVIDENCE_ALLOWED_HOSTS


def _is_loopback(hostname: str) -> bool:
    try:
        return ipaddress.ip_address(hostname).is_loopback
    except ValueError:
        return False


def validate_evidence_url(url: str, *, allowed_hosts: frozenset[str] | None = None) -> str:
    """Validate a control-plane evidence URL before posting a capability token."""
    if not isinstance(url, str) or not url.strip():
        raise EvidenceDeliveryError("evidence URL is required")
    candidate = url.strip()
    parsed = urlsplit(candidate)
    if parsed.scheme not in {"http", "https"}:
        raise EvidenceDeliveryError("evidence URL must use http or https")
    if parsed.username or parsed.password:
        raise EvidenceDeliveryError("evidence URL must not contain credentials")
    if parsed.hostname is None:
        raise EvidenceDeliveryError("evidence URL must include a host")
    hostname = parsed.hostname.lower().rstrip(".")
    hosts = allowed_hosts if allowed_hosts is not None else evidence_allowed_hosts()
    if hostname not in hosts and not _is_loopback(hostname):
        raise EvidenceDeliveryError("evidence host is not allowlisted")
    if parsed.fragment:
        raise EvidenceDeliveryError("evidence URL must not contain a fragment")
    return candidate


def mcp_control_base_url(endpoint: str) -> str | None:
    """Derive the reference MCP server's control base URL from its MCP endpoint."""

    if not isinstance(endpoint, str) or not endpoint.strip():
        return None
    parsed = urlsplit(endpoint.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    path = parsed.path.rstrip("/")
    path = path.removesuffix("/mcp")
    return urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))


def register_mcp_component_context(
    endpoint: str,
    *,
    run_id: str,
    evidence_url: str,
    token: str,
    timeout_seconds: float = 2.0,
) -> bool:
    """Register a run-scoped evidence capability over the authenticated side channel.

    The reference MCP server binds this capability to the run in its own
    process memory; the token never appears in MCP tool arguments or ``_meta``.
    A target that does not implement the control route returns a non-2xx
    response and component evidence is simply unavailable for that target.
    """

    base = mcp_control_base_url(endpoint)
    control_token = os.environ.get("ASL_MCP_CONTROL_TOKEN", "").strip()
    if not base or not control_token or not run_id:
        return False
    try:
        with httpx2.Client(timeout=timeout_seconds) as client:
            response = client.post(
                f"{base}/internal/v1/run-context",
                headers={"Authorization": f"Bearer {control_token}"},
                json={
                    "run_id": run_id,
                    "evidence_url": evidence_url,
                    "token": token,
                },
            )
    except (httpx2.HTTPError, httpx2.InvalidURL):
        return False
    return 200 <= response.status_code < 300


def post_evidence(
    url: str,
    token: str,
    payload: dict[str, Any],
    *,
    timeout_seconds: float = 3.0,
    attempts: int = 2,
    transport: httpx2.BaseTransport | None = None,
) -> dict[str, Any]:
    """Post one producer event, retrying transport/5xx failures.

    A 2xx response is the only success signal. 4xx responses are returned to
    the caller as failures without retrying because a retry cannot repair an
    invalid capability or payload.
    """
    target = validate_evidence_url(url)
    last_error: str | None = None
    last_status: int | None = None
    last_transport = False
    for attempt in range(max(1, attempts)):
        try:
            with httpx2.Client(timeout=timeout_seconds, transport=transport) as client:
                response = client.post(
                    target,
                    headers={"x-asl-component-token": token},
                    json=payload,
                )
        except (httpx2.HTTPError, httpx2.InvalidURL) as exc:
            last_error = type(exc).__name__
            last_status = None
            last_transport = True
            if attempt + 1 < attempts:
                continue
            break
        if 200 <= response.status_code < 300:
            try:
                body = response.json()
            except ValueError:
                body = {}
            return body if isinstance(body, dict) else {}
        last_error = f"HTTP_{response.status_code}"
        last_status = response.status_code
        last_transport = False
        if response.status_code < 500:
            break
    raise EvidenceDeliveryError(
        last_error or "evidence delivery failed",
        status_code=last_status,
        transport_error=last_transport,
    )
