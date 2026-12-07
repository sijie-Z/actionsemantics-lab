"""Log redaction for run capabilities and database URLs (Gate 6)."""

from __future__ import annotations

import logging

import pytest

import services.security.log_redaction  # noqa: F401 - installing the factory is the point

pytestmark = pytest.mark.unit


def test_proxy_capability_is_redacted_from_access_log_arguments(
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret = "s3cr3t-capability-value"
    with caplog.at_level(logging.INFO, logger="uvicorn.access"):
        logging.getLogger("uvicorn.access").info(
            '%s - "%s %s HTTP/%s" %d',
            "127.0.0.1",
            "POST",
            # The factory must see the secret before it reaches a handler; this
            # test would be pointless without logging it.
            f"/internal/run-proxy/abc/mcp?asl_proxy_token={secret}",  # lgtm[py/clear-text-logging-sensitive-data]
            "1.1",
            200,
        )
    assert secret not in caplog.text
    assert "asl_proxy_token=[redacted]" in caplog.text


def test_database_password_is_redacted_from_log_messages(
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret = "local-password-change-me"
    with caplog.at_level(logging.WARNING, logger="services.api.app"):
        logging.getLogger("services.api.app").warning(
            "connect failed for %s",
            # Intentional: the redaction factory rewrites the URL password
            # before any handler formats the record.
            f"postgresql://asl_control_login:{secret}@127.0.0.1:55432/actionsemantics",  # lgtm[py/clear-text-logging-sensitive-data]
        )
    assert secret not in caplog.text
    assert "[redacted]@" in caplog.text
