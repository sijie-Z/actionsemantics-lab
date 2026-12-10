"""Unit tests for the proxy's pure helpers (no upstream, no database)."""

from __future__ import annotations

import base64

import httpx2
import pytest
from starlette.requests import Request

from services.proxy.app import (
    HOP_BY_HOP_HEADERS,
    INTERNAL_HEADERS,
    _decode_name,
    _fault_attempt_targets,
    _fault_matches,
    _find_param,
    _forward_request_headers,
    _forward_response_headers,
    _header_value_matches,
    _request_record_id,
    _validate_mcp_params,
    _validate_modern,
)


def _request(headers: list[tuple[bytes, bytes]]) -> Request:
    return Request({"type": "http", "method": "POST", "path": "/mcp", "headers": headers})


def test_forward_request_headers_strips_framing_and_internal() -> None:
    request = _request(
        [
            (b"host", b"example"),
            (b"content-length", b"10"),
            (b"connection", b"keep-alive"),
            (b"x-asl-run-id", b"run"),
            (b"x-asl-request-record-id", b"record"),
            (b"mcp-name", b"issue_refund"),
            (b"accept", b"application/json"),
        ]
    )
    forwarded = _forward_request_headers(request)
    assert set(forwarded) == {"mcp-name", "accept"}
    assert "content-length" not in forwarded
    assert not (set(forwarded) & INTERNAL_HEADERS)


def test_forward_response_headers_strips_framing_only() -> None:
    response = httpx2.Response(
        200,
        headers={
            "content-type": "text/event-stream",
            "content-length": "5",
            "connection": "keep-alive",
            "transfer-encoding": "chunked",
            "mcp-session-id": "abc",
        },
    )
    forwarded = _forward_response_headers(response)
    assert forwarded == {
        "content-type": "text/event-stream",
        "mcp-session-id": "abc",
    }
    assert not (set(forwarded) & HOP_BY_HOP_HEADERS)


def test_decode_name_handles_plain_and_base64_sentinels() -> None:
    assert _decode_name("plain-name") == "plain-name"
    encoded = base64.b64encode("工具-1".encode()).decode()
    assert _decode_name(f"=?base64?{encoded}?=") == "工具-1"
    with pytest.raises(ValueError):
        _decode_name("=?base64?not-base64!?=")


def test_find_param_prefers_arguments_over_decoy_params() -> None:
    body = {
        "params": {
            "name": "decoy",
            "arguments": {"my_param": "real"},
        }
    }
    assert _find_param(body, "my-param") == (True, "real")
    assert _find_param(body, "MY-PARAM") == (True, "real")
    assert _find_param(body, "missing") == (False, None)


def test_find_param_handles_non_dict_params_and_arguments() -> None:
    assert _find_param({"params": "nope"}, "x") == (False, None)
    assert _find_param({"params": {"arguments": []}}, "x") == (False, None)
    assert _find_param({"params": {"x": 1}}, "x") == (True, 1)


def test_header_value_matches_types() -> None:
    assert _header_value_matches(True, "true") is True
    assert _header_value_matches(True, "false") is False
    assert _header_value_matches(False, "false") is True
    assert _header_value_matches(7, "7") is True
    assert _header_value_matches(7, "8") is False
    assert _header_value_matches("abc", "abc") is True
    assert _header_value_matches(["abc"], "abc") is False


def test_validate_mcp_params_matches_skips_and_rejects() -> None:
    body = {"params": {"name": "issue_refund", "arguments": {"amount": 5}}}
    assert _validate_mcp_params({"mcp-param-amount": "5"}, body) == (True, None)
    assert _validate_mcp_params({"mcp-param-amount": "6"}, body) == (
        False,
        "mcp-param-amount does not match the JSON-RPC parameter",
    )
    assert _validate_mcp_params({"mcp-param-unknown": "x"}, body) == (True, None)
    assert _validate_mcp_params({"mcp-param-amount": "=?base64?bad!?="}, body) == (
        False,
        "invalid Base64 sentinel for mcp-param-amount",
    )


def test_validate_modern_legacy_and_required() -> None:
    body = {"method": "tools/call", "params": {"name": "issue_refund"}}
    assert _validate_modern({"accept": "application/json"}, body) == (True, None)
    assert _validate_modern({}, body, require_modern=True) == (
        False,
        "MCP-Protocol-Version is required for modern target",
    )


def test_validate_modern_rejects_header_mismatches() -> None:
    body = {"method": "tools/call", "params": {"name": "issue_refund"}}
    version = "2026-07-28"
    base = {
        "mcp-protocol-version": version,
        "accept": "application/json, text/event-stream",
        "mcp-method": "tools/call",
        "mcp-name": "issue_refund",
    }
    assert _validate_modern(base, body) == (True, None)
    assert _validate_modern({**base, "accept": "application/json"}, body) == (
        False,
        "Accept must include application/json and text/event-stream",
    )
    assert _validate_modern({**base, "mcp-method": "tools/list"}, body) == (
        False,
        "Mcp-Method does not match JSON-RPC method",
    )
    assert _validate_modern({**base, "mcp-name": "other"}, body) == (
        False,
        "Mcp-Name does not match body name/uri",
    )
    assert _validate_modern({"mcp-protocol-version": version}, body)[0] is False
    meta_body = {
        "method": "tools/call",
        "params": {
            "name": "issue_refund",
            "_meta": {"io.modelcontextprotocol/protocolVersion": "old"},
        },
    }
    assert _validate_modern(base, meta_body) == (
        False,
        "MCP-Protocol-Version does not match body metadata",
    )


def test_fault_attempt_targets() -> None:
    assert _fault_attempt_targets({"params": {"attempt_no": 2}}) == {2}
    assert _fault_attempt_targets({"params": {"attempt_no": True}}) == set()
    assert _fault_attempt_targets({"params": {"attempt_no": "2"}}) == set()
    assert _fault_attempt_targets({"params": {"attempt_numbers": [1, 2, True, "3"]}}) == {1, 2}
    assert _fault_attempt_targets({"params": {"attempt_numbers": "1,2"}}) == set()
    assert _fault_attempt_targets({"params": []}) is None
    assert _fault_attempt_targets({}) is None


def test_fault_matches_method_and_attempts() -> None:
    body = {"method": "tools/call"}
    assert _fault_matches(None, body) is False
    assert _fault_matches({"params": {"method": "tools/list"}}, body) is False
    assert _fault_matches({"params": {"method": "tools/call"}}, body) is True
    assert _fault_matches({"params": {"attempt_numbers": [2]}}, body, attempt_no=1) is False
    assert _fault_matches({"params": {"attempt_numbers": [2]}}, body, attempt_no=2) is True


def test_request_record_prefers_header_then_meta_and_never_arguments() -> None:
    record = "33333333-3333-4333-8333-333333333333"
    other = "44444444-4444-4444-8444-444444444444"
    body = {"params": {"_meta": {"asl/request_record_id": record}}}
    assert _request_record_id({"x-asl-request-record-id": other}, body) == other
    assert _request_record_id({}, body) == record
    arguments_only = {"params": {"arguments": {"asl_request_id": record}}}
    assert _request_record_id({}, arguments_only) is None
    assert _request_record_id({}, {"params": {"_meta": {"asl/request_record_id": "bad"}}}) is None
