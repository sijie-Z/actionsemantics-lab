from __future__ import annotations

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from services.payment_simulator.app import require_internal_bearer


def _request() -> Request:
    return Request({"type": "http", "method": "GET", "path": "/", "headers": []})


@pytest.fixture(autouse=True)
def _clear_payment_auth_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "ASL_PAYMENT_API_TOKEN",
        "ASL_PAYMENT_MCP_TOKEN",
        "ASL_PAYMENT_INTERNAL_TOKEN",
        "ASL_PAYMENT_REVOKED_TOKENS",
        "ASL_ALLOW_LEGACY_PAYMENT_BEARER",
    ):
        monkeypatch.delenv(name, raising=False)


def test_caller_tokens_identify_api_mcp_and_enabled_legacy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ASL_PAYMENT_API_TOKEN", "api-token")
    monkeypatch.setenv("ASL_PAYMENT_MCP_TOKEN", "mcp-token")
    monkeypatch.setenv("ASL_PAYMENT_INTERNAL_TOKEN", "legacy-token")
    monkeypatch.setenv("ASL_ALLOW_LEGACY_PAYMENT_BEARER", "true")
    request = _request()
    assert require_internal_bearer(request, "Bearer api-token") == "api"
    assert request.state.payment_caller == "api"
    assert require_internal_bearer(_request(), "Bearer mcp-token") == "mcp"
    assert require_internal_bearer(_request(), "Bearer legacy-token") == "legacy"


def test_legacy_token_is_ignored_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ASL_PAYMENT_API_TOKEN", "api-token")
    monkeypatch.setenv("ASL_PAYMENT_INTERNAL_TOKEN", "legacy-token")
    with pytest.raises(HTTPException) as rejected:
        require_internal_bearer(_request(), "Bearer legacy-token")
    assert rejected.value.status_code == 401
    assert require_internal_bearer(_request(), "Bearer api-token") == "api"


@pytest.mark.parametrize("value", ["false", "0", "off", ""])
def test_legacy_token_stays_disabled_for_non_truthy_flags(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("ASL_PAYMENT_API_TOKEN", "api-token")
    monkeypatch.setenv("ASL_PAYMENT_INTERNAL_TOKEN", "legacy-token")
    monkeypatch.setenv("ASL_ALLOW_LEGACY_PAYMENT_BEARER", value)
    with pytest.raises(HTTPException) as rejected:
        require_internal_bearer(_request(), "Bearer legacy-token")
    assert rejected.value.status_code == 401


def test_duplicate_token_values_fail_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ASL_PAYMENT_API_TOKEN", "same-token")
    monkeypatch.setenv("ASL_PAYMENT_MCP_TOKEN", "same-token")
    monkeypatch.delenv("ASL_PAYMENT_INTERNAL_TOKEN", raising=False)
    with pytest.raises(HTTPException) as ambiguous:
        require_internal_bearer(_request(), "Bearer same-token")
    assert ambiguous.value.status_code == 503
    assert ambiguous.value.detail == "PAYMENT_AUTH_AMBIGUOUS"


def test_wrong_bearer_is_401_and_unconfigured_is_503(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ASL_PAYMENT_API_TOKEN", "api-token")
    monkeypatch.delenv("ASL_PAYMENT_MCP_TOKEN", raising=False)
    monkeypatch.delenv("ASL_PAYMENT_INTERNAL_TOKEN", raising=False)
    with pytest.raises(HTTPException) as wrong:
        require_internal_bearer(_request(), "Bearer nope")
    assert wrong.value.status_code == 401
    monkeypatch.delenv("ASL_PAYMENT_API_TOKEN", raising=False)
    with pytest.raises(HTTPException) as missing:
        require_internal_bearer(_request(), "Bearer anything")
    assert missing.value.status_code == 503


def test_comma_separated_tokens_allow_rotation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ASL_PAYMENT_API_TOKEN", "old-token, new-token")
    assert require_internal_bearer(_request(), "Bearer old-token") == "api"
    assert require_internal_bearer(_request(), "Bearer new-token") == "api"


def test_revoked_token_is_rejected_even_if_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ASL_PAYMENT_API_TOKEN", "active-token,revoked-token")
    monkeypatch.setenv("ASL_PAYMENT_REVOKED_TOKENS", "revoked-token")
    with pytest.raises(HTTPException) as revoked:
        require_internal_bearer(_request(), "Bearer revoked-token")
    assert revoked.value.status_code == 401
    assert require_internal_bearer(_request(), "Bearer active-token") == "api"


def test_duplicate_within_one_caller_is_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ASL_PAYMENT_API_TOKEN", "same, same")
    assert require_internal_bearer(_request(), "Bearer same") == "api"
