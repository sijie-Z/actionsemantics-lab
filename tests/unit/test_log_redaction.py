"""Log redaction for run capabilities and database URLs (Gate 6)."""

from __future__ import annotations

import logging
from pathlib import Path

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


def test_component_and_environment_tokens_are_redacted() -> None:
    record = _redacted_record(
        "evidence=%s env=%s",
        (
            "https://api/internal/run-events/abc?asl_component_token=component-secret",
            "ASL_PAYMENT_EVIDENCE_TOKEN=payment-secret",
        ),
    )
    message = record.getMessage()
    assert "component-secret" not in message
    assert "payment-secret" not in message
    assert "asl_component_token=[redacted]" in message
    assert "ASL_PAYMENT_EVIDENCE_TOKEN=[redacted]" in message


def test_bearer_tokens_are_redacted() -> None:
    record = _redacted_record(
        "Authorization: %s",
        ("Bearer eyJhbGciOiJIUzI1NiJ9.secret-token",),
    )
    message = record.getMessage()
    assert "eyJhbGciOiJIUzI1NiJ9.secret-token" not in message
    assert "Bearer [redacted]" in message


SERVICE_FILES = (
    "services/payment_simulator/app.py",
    "services/mcp_refund_server/app.py",
    "services/oracle_service/app.py",
    "services/proxy/main.py",
)


@pytest.mark.parametrize("relative_path", SERVICE_FILES)
def test_component_services_install_the_redaction_factory(relative_path: str) -> None:
    root = Path(__file__).resolve().parents[2]
    text = (root / relative_path).read_text(encoding="utf-8")
    assert "install_log_redaction()" in text


def test_secret_split_across_args_is_redacted() -> None:
    record = _redacted_record("%s%s", ("asl_component_token=", "split-secret"))
    message = record.getMessage()
    assert "split-secret" not in message
    assert "asl_component_token=[redacted]" in message


def test_token_template_with_placeholder_does_not_break_formatting() -> None:
    record = _redacted_record("asl_component_token=%s", ("template-secret",))
    message = record.getMessage()
    assert "template-secret" not in message
    assert message == "asl_component_token=[redacted]"


def test_bearer_placeholder_template_is_redacted() -> None:
    record = _redacted_record("Authorization: Bearer %s", ("placeholder-secret",))
    message = record.getMessage()
    assert "placeholder-secret" not in message
    assert "Bearer [redacted]" in message
