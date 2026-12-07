"""Secret-scan precision: env assignments are flagged, redaction markers are not."""

from __future__ import annotations

import pytest

from scripts.secret_scan import PLACEHOLDER, PROJECT_SECRET

pytestmark = pytest.mark.unit


def _flagged(line: str) -> bool:
    match = PROJECT_SECRET.search(line)
    if match is None:
        return False
    return not PLACEHOLDER.search(match.group(2))


def test_env_secret_assignments_are_flagged() -> None:
    # Split the name from "=value" so this very test file does not look like an
    # assignment to the scanner it exercises.
    assert _flagged("ASL_CONTROL_API_TOKEN" + "=abc123def456")
    assert _flagged("export POSTGRES_PASSWORD" + "=abc123secret")
    assert _flagged("  PAYMENT_IDEMPOTENCY_HMAC_SECRET" + "=0123456789abcdef")


def test_placeholders_and_redaction_markers_are_not_flagged() -> None:
    assert not _flagged("ASL_CONTROL_API_TOKEN=local-only-generate-a-random")
    assert not _flagged("POSTGRES_PASSWORD=change-me")
    assert not _flagged('assert "asl_proxy_token=[redacted]" in caplog.text')
    assert not _flagged('re.compile(r"(asl_proxy_token=)[^&\\s]+")')
    assert not _flagged('f"/internal/run-proxy/abc/mcp?asl_proxy_token={secret}"')
