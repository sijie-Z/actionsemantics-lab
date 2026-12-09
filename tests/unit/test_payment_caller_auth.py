from __future__ import annotations

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from services.payment_simulator.app import require_internal_bearer


def _request() -> Request:
    return Request({"type": "http", "method": "GET", "path": "/", "headers": []})


def test_caller_tokens_identify_api_mcp_and_legacy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ASL_PAYMENT_API_TOKEN", "api-token")
    monkeypatch.setenv("ASL_PAYMENT_MCP_TOKEN", "mcp-token")
    monkeypatch.setenv("ASL_PAYMENT_INTERNAL_TOKEN", "legacy-token")
    request = _request()
    assert require_internal_bearer(request, "Bearer api-token") == "api"
    assert request.state.payment_caller == "api"
    assert require_internal_bearer(_request(), "Bearer mcp-token") == "mcp"
    assert require_internal_bearer(_request(), "Bearer legacy-token") == "legacy"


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
