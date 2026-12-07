"""Log redaction for run capabilities and database URLs (Gate 6)."""

from __future__ import annotations

import logging

import pytest

import services.security.log_redaction  # noqa: F401 - installing the factory is the point

pytestmark = pytest.mark.unit


def _redacted_record(msg: str, args: tuple[object, ...]) -> logging.LogRecord:
    """Build a record through the installed factory, exactly as logging does."""
    return logging.getLogRecordFactory()(
        "uvicorn.access", logging.INFO, __file__, 1, msg, args, None
    )


def test_proxy_capability_is_redacted_from_access_log_arguments() -> None:
    secret = "s3cr3t-capability-value"
    record = _redacted_record(
        '%s - "%s %s HTTP/%s" %d',
        (
            "127.0.0.1",
            "POST",
            f"/internal/run-proxy/abc/mcp?asl_proxy_token={secret}",
            "1.1",
            200,
        ),
    )
    message = record.getMessage()
    assert secret not in message
    assert "asl_proxy_token=[redacted]" in message


def test_database_password_is_redacted_from_log_messages() -> None:
    secret = "local-password-change-me"
    record = _redacted_record(
        "connect failed for %s",
        (f"postgresql://asl_control_login:{secret}@127.0.0.1:55432/actionsemantics",),
    )
    message = record.getMessage()
    assert secret not in message
    assert "[redacted]@" in message
