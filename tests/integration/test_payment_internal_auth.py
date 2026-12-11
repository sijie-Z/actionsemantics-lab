"""Payment Simulator internal routes require the shared internal bearer."""

from __future__ import annotations

import os
import uuid
from typing import Any

import httpx2
import pytest

pytestmark = pytest.mark.integration


def _headers(token: str | None = None) -> dict[str, str]:
    value = token if token is not None else os.environ.get("ASL_PAYMENT_API_TOKEN", "")
    return {"Authorization": f"Bearer {value}"}


@pytest.fixture(autouse=True)
def _legacy_token_disabled_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ASL_ALLOW_LEGACY_PAYMENT_BEARER", raising=False)


def _refund_body() -> dict[str, Any]:
    return {
        "refund_case_id": "CASE-G1-001",
        "order_id": "ORDER-G1-001",
        "provider_payment_id": "PAY-G1-001",
        "amount_minor": 1000,
        "currency": "USD",
        "idempotency_key": f"auth-{uuid.uuid4()}",
        "commit_mode": "detached",
        "commit_delay_ms": 30000,
    }


def _internal_calls(payment_url: str, operation_id: str) -> dict[str, Any]:
    return {
        "create": (
            "POST",
            f"{payment_url}/internal/refunds",
            {"json": _refund_body()},
        ),
        "cancel": (
            "POST",
            f"{payment_url}/internal/refunds/{operation_id}/cancel",
            {},
        ),
        "jobs": (
            "GET",
            f"{payment_url}/internal/refunds/CASE-G1-001/jobs",
            {},
        ),
        "evidence": (
            "PUT",
            f"{payment_url}/internal/runs/{uuid.uuid4()}/evidence",
            {"json": {"evidence_url": "http://127.0.0.1:1/x", "token": "t"}},
        ),
    }


def test_internal_routes_reject_missing_wrong_and_malformed_bearer(
    gate1_services: dict[str, Any],
) -> None:
    payment_url = gate1_services["payment_url"]
    operation_id = f"op-{uuid.uuid4()}"
    with httpx2.Client(timeout=10.0) as client:
        for name, (method, url, kwargs) in _internal_calls(payment_url, operation_id).items():
            missing = client.request(method, url, **kwargs)
            assert missing.status_code == 401, (name, missing.text)
            assert missing.headers.get("www-authenticate") == "Bearer"

            wrong = client.request(
                method, url, headers=_headers("not-the-internal-token"), **kwargs
            )
            assert wrong.status_code == 401, (name, wrong.text)

            malformed = client.request(
                method, url, headers={"Authorization": "Basic abc"}, **kwargs
            )
            assert malformed.status_code == 401, (name, malformed.text)


def test_internal_routes_fail_closed_when_bearer_is_unconfigured(
    gate1_services: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in (
        "ASL_PAYMENT_API_TOKEN",
        "ASL_PAYMENT_MCP_TOKEN",
        "ASL_PAYMENT_INTERNAL_TOKEN",
    ):
        monkeypatch.delenv(name, raising=False)
    payment_url = gate1_services["payment_url"]
    operation_id = f"op-{uuid.uuid4()}"
    with httpx2.Client(timeout=10.0) as client:
        for name, (method, url, kwargs) in _internal_calls(payment_url, operation_id).items():
            response = client.request(method, url, headers=_headers("anything"), **kwargs)
            assert response.status_code == 503, (name, response.text)
            assert response.json()["detail"] == "PAYMENT_AUTH_NOT_CONFIGURED"


def test_valid_bearer_allows_create_cancel_and_jobs(
    gate1_services: dict[str, Any],
) -> None:
    payment_url = gate1_services["payment_url"]
    headers = _headers()
    created = httpx2.post(
        f"{payment_url}/internal/refunds", headers=headers, json=_refund_body(), timeout=10.0
    )
    assert created.status_code == 201, created.text
    operation_id = created.json()["provider_operation_id"]

    jobs = httpx2.get(
        f"{payment_url}/internal/refunds/CASE-G1-001/jobs", headers=headers, timeout=10.0
    )
    assert jobs.status_code == 200, jobs.text
    assert jobs.json()["authoritative_for_accepted_jobs"] is True
    assert operation_id in {op["provider_operation_id"] for op in jobs.json()["operations"]}

    cancelled = httpx2.post(
        f"{payment_url}/internal/refunds/{operation_id}/cancel", headers=headers, timeout=10.0
    )
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "CANCELLED_BEFORE_COMMIT"


def test_api_and_mcp_tokens_are_identified_and_channel_scoped(
    gate1_services: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ASL_PAYMENT_API_TOKEN", "api-caller-token")
    monkeypatch.setenv("ASL_PAYMENT_MCP_TOKEN", "mcp-caller-token")
    monkeypatch.setenv("ASL_PAYMENT_EVIDENCE_TOKEN", "evidence-capability")
    payment_url = gate1_services["payment_url"]
    with httpx2.Client(timeout=10.0) as client:
        for caller in ("api", "mcp"):
            token = f"{caller}-caller-token"
            created = client.post(
                f"{payment_url}/internal/refunds",
                headers={"Authorization": f"Bearer {token}"},
                json=_refund_body(),
            )
            assert created.status_code == 201, (caller, created.text)

        run_id = str(uuid.uuid4())
        bad_url = {"evidence_url": "http://127.0.0.1:1/not-the-ingest", "token": "t"}
        mcp_attempt = client.put(
            f"{payment_url}/internal/runs/{run_id}/evidence",
            headers={
                "Authorization": "Bearer mcp-caller-token",
                "x-asl-internal-token": "evidence-capability",
            },
            json=bad_url,
        )
        assert mcp_attempt.status_code == 403, mcp_attempt.text
        assert "control API token" in mcp_attempt.json()["detail"]

        api_attempt = client.put(
            f"{payment_url}/internal/runs/{run_id}/evidence",
            headers={
                "Authorization": "Bearer api-caller-token",
                "x-asl-internal-token": "evidence-capability",
            },
            json=bad_url,
        )
        # Authentication passed; the URL-shape check rejects the bad target.
        assert api_attempt.status_code == 422, api_attempt.text


def test_legacy_token_is_rejected_unless_explicitly_enabled(
    gate1_services: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ASL_PAYMENT_INTERNAL_TOKEN", "legacy-caller-token")
    payment_url = gate1_services["payment_url"]
    legacy = {"Authorization": "Bearer legacy-caller-token"}
    with httpx2.Client(timeout=10.0) as client:
        rejected = client.get(f"{payment_url}/internal/refunds/CASE-G1-001/jobs", headers=legacy)
        assert rejected.status_code == 401, rejected.text

        monkeypatch.setenv("ASL_ALLOW_LEGACY_PAYMENT_BEARER", "true")
        allowed = client.get(f"{payment_url}/internal/refunds/CASE-G1-001/jobs", headers=legacy)
        assert allowed.status_code == 200, allowed.text


def test_legacy_caller_cannot_register_evidence_channels(
    gate1_services: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ASL_PAYMENT_INTERNAL_TOKEN", "legacy-caller-token")
    monkeypatch.setenv("ASL_ALLOW_LEGACY_PAYMENT_BEARER", "true")
    monkeypatch.setenv("ASL_PAYMENT_EVIDENCE_TOKEN", "evidence-capability")
    run_id = str(uuid.uuid4())
    response = httpx2.put(
        f"{gate1_services['payment_url']}/internal/runs/{run_id}/evidence",
        headers={
            "Authorization": "Bearer legacy-caller-token",
            "x-asl-internal-token": "evidence-capability",
        },
        json={
            "evidence_url": f"http://127.0.0.1:1/internal/run-events/{run_id}",
            "token": "t",
        },
        timeout=10.0,
    )
    assert response.status_code == 403, response.text
    assert "control API token" in response.json()["detail"]
