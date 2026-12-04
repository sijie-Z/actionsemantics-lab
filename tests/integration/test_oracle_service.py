"""NFR-002: Oracle is reachable only through the standalone local HTTP service."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import httpx2
import pytest

from services.oracle.base import OracleAdapter
from services.oracle_service.app import build_oracle_app
from tests.protocol.uvicorn_runner import RunningAsgiApp, start_asgi_app, stop_asgi_app

pytestmark = pytest.mark.integration

SERVICE_TOKEN = "test-oracle-service-token-4f9c2a"
UNAVAILABLE_BODY = {
    "code": "ORACLE_UNAVAILABLE",
    "message": "oracle snapshot unavailable",
}
UNAUTHORIZED_BODY = {
    "code": "UNAUTHORIZED",
    "message": "missing or invalid bearer token",
}
SECRET_FRAGMENTS = (
    "local-oracle-only-change-me",
    "asl_oracle_login",
    "ORACLE_DATABASE_URL",
    SERVICE_TOKEN,
)


def _auth() -> dict[str, str]:
    return {"Authorization": f"Bearer {SERVICE_TOKEN}"}


def _assert_no_secrets(text: str) -> None:
    for fragment in SECRET_FRAGMENTS:
        assert fragment not in text, f"leaked {fragment!r}"


@pytest.fixture(scope="module")
def oracle_http(gate1_services: dict[str, Any]) -> Iterator[RunningAsgiApp]:
    """Run the Oracle service against the Gate 1 database with bearer auth on."""
    running = start_asgi_app(build_oracle_app(service_token=SERVICE_TOKEN))
    try:
        yield running
    finally:
        stop_asgi_app(running)


def test_health_is_unauthenticated(oracle_http: RunningAsgiApp) -> None:
    with httpx2.Client(base_url=oracle_http.base_url, timeout=10.0, trust_env=False) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "oracle"}
    _assert_no_secrets(response.text)


@pytest.mark.parametrize(
    "authorization",
    [None, "Bearer wrong-token", "Basic dGVzdDp0ZXN0"],
)
def test_snapshot_requires_configured_bearer_token(
    oracle_http: RunningAsgiApp,
    authorization: str | None,
) -> None:
    headers = {} if authorization is None else {"Authorization": authorization}
    with httpx2.Client(base_url=oracle_http.base_url, timeout=10.0, trust_env=False) as client:
        response = client.get(
            "/snapshot",
            params={"refund_case_id": "CASE-G1-001"},
            headers=headers,
        )
    assert response.status_code == 401
    assert response.json() == UNAUTHORIZED_BODY
    assert response.headers.get("www-authenticate") == "Bearer"
    _assert_no_secrets(response.text)


def test_snapshot_returns_scoped_snapshot(oracle_http: RunningAsgiApp) -> None:
    params = {
        "refund_case_id": "CASE-G1-001",
        "run_id": "run-oracle-http-1",
        "order_id": "ORDER-G1-001",
    }
    with httpx2.Client(base_url=oracle_http.base_url, timeout=10.0, trust_env=False) as client:
        response = client.get("/snapshot", params=params, headers=_auth())
    assert response.status_code == 200
    snapshot = response.json()
    assert snapshot["refund_case_id"] == "CASE-G1-001"
    assert snapshot["run_id"] == "run-oracle-http-1"
    assert snapshot["order_id"] == "ORDER-G1-001"
    assert snapshot["scope"] == {
        "refund_case_id": "CASE-G1-001",
        "run_id": "run-oracle-http-1",
        "order_id": "ORDER-G1-001",
    }
    assert snapshot["query_version"] == "oracle-refund-v1"
    assert snapshot["outcome"] == "UNKNOWN"
    assert snapshot["effect_count"] == 0
    assert snapshot["refund_case_exists"] is True
    assert len(snapshot["snapshot_hash"]) == 64
    _assert_no_secrets(response.text)


def test_snapshot_wrong_order_returns_unknown(oracle_http: RunningAsgiApp) -> None:
    params = {
        "refund_case_id": "CASE-G1-001",
        "run_id": "run-oracle-http-2",
        "order_id": "ORDER-G1-002",
    }
    with httpx2.Client(base_url=oracle_http.base_url, timeout=10.0, trust_env=False) as client:
        response = client.get("/snapshot", params=params, headers=_auth())
    assert response.status_code == 200
    snapshot = response.json()
    assert snapshot["outcome"] == "UNKNOWN"
    assert snapshot["confidence"] == "UNKNOWN"
    assert snapshot["effect_count"] == 0
    assert snapshot["error_code"] == "ORACLE_SCOPE_MISMATCH"
    assert snapshot["order_id"] == "ORDER-G1-002"
    _assert_no_secrets(response.text)


def test_snapshot_without_configured_token_is_open_only_with_explicit_opt_in(
    gate1_services: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Blank token is usable only with the explicit loopback escape hatch."""
    monkeypatch.setenv("ASL_ORACLE_ALLOW_INSECURE", "1")
    running = start_asgi_app(build_oracle_app(service_token=""))
    try:
        with httpx2.Client(base_url=running.base_url, timeout=10.0, trust_env=False) as client:
            response = client.get("/snapshot", params={"refund_case_id": "CASE-G1-001"})
    finally:
        stop_asgi_app(running)
    assert response.status_code == 200
    assert response.json()["refund_case_id"] == "CASE-G1-001"
    _assert_no_secrets(response.text)


def test_blank_token_fails_closed(
    gate1_services: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ASL_ORACLE_ALLOW_INSECURE", raising=False)
    running = start_asgi_app(build_oracle_app(service_token=""))
    try:
        with httpx2.Client(base_url=running.base_url, timeout=10.0, trust_env=False) as client:
            response = client.get("/snapshot", params={"refund_case_id": "CASE-G1-001"})
    finally:
        stop_asgi_app(running)
    assert response.status_code == 503
    assert response.json()["code"] == "ORACLE_AUTH_NOT_CONFIGURED"
    _assert_no_secrets(response.text)


def test_unexpected_failure_returns_stable_503_without_secrets(
    caplog: pytest.LogCaptureFixture,
) -> None:
    sentinel_url = (
        "postgresql://asl_oracle_login:local-oracle-only-change-me@db.invalid:5432/actionsemantics"
    )
    sensitive_token = "failure-path-token-do-not-leak"

    def failing_adapter() -> OracleAdapter:
        raise RuntimeError(f"cannot connect to {sentinel_url} using {sensitive_token}")

    running = start_asgi_app(
        build_oracle_app(service_token=SERVICE_TOKEN, adapter_factory=failing_adapter)
    )
    try:
        with (
            caplog.at_level("ERROR"),
            httpx2.Client(
                base_url=running.base_url,
                timeout=10.0,
                trust_env=False,
            ) as client,
        ):
            response = client.get(
                "/snapshot",
                params={"refund_case_id": "CASE-G1-001"},
                headers=_auth(),
            )
    finally:
        stop_asgi_app(running)

    assert response.status_code == 503
    assert response.json() == UNAVAILABLE_BODY
    combined = response.text + "\n" + caplog.text
    for fragment in (*SECRET_FRAGMENTS, sentinel_url, sensitive_token):
        assert fragment not in combined, f"leaked {fragment!r}"


def test_service_token_can_be_configured_by_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The factory reads ASL_ORACLE_SERVICE_TOKEN when no argument is supplied."""
    monkeypatch.setenv("ASL_ORACLE_SERVICE_TOKEN", SERVICE_TOKEN)
    running = start_asgi_app(build_oracle_app())
    try:
        with httpx2.Client(base_url=running.base_url, timeout=10.0, trust_env=False) as client:
            response = client.get("/snapshot", params={"refund_case_id": "CASE-G1-001"})
    finally:
        stop_asgi_app(running)
    assert response.status_code == 401
    assert response.json() == UNAUTHORIZED_BODY
    _assert_no_secrets(response.text)
