"""Unit tests for replay sandbox identifier and URL helpers (no database)."""

from __future__ import annotations

import pytest

from services.sandbox.reset import _sandbox_url, sandbox_identifiers

INITIAL_STATE = {
    "refund_case_id": "CASE-G1-001",
    "order_id": "ORDER-G1-001",
    "provider_payment_id": "PAY-G1-001",
    "amount_minor": 5000,
    "currency": "USD",
}


def test_identifiers_are_deterministic_and_namespaced() -> None:
    identifiers = sandbox_identifiers(INITIAL_STATE, "abc123")
    assert identifiers == {
        "refund_case_id": "CASE-REPLAY-abc123",
        "order_id": "ORDER-REPLAY-abc123",
        "provider_payment_id": "PAY-REPLAY-abc123",
        "amount_minor": 5000,
        "currency": "USD",
        "order_total_minor": 10000,
        "captured_amount_minor": 10000,
    }
    assert sandbox_identifiers(INITIAL_STATE, "abc123") == identifiers


def test_explicit_totals_are_respected() -> None:
    identifiers = sandbox_identifiers(
        {
            **INITIAL_STATE,
            "order_total_minor": 20000,
            "captured_amount_minor": 15000,
        },
        "totals1",
    )
    assert identifiers["order_total_minor"] == 20000
    assert identifiers["captured_amount_minor"] == 15000


@pytest.mark.parametrize("suffix", ["", "a-b", "a b", "a_b"])
def test_invalid_suffix_is_rejected(suffix: str) -> None:
    with pytest.raises(ValueError, match="alphanumeric"):
        sandbox_identifiers(INITIAL_STATE, suffix)


def test_sandbox_url_requires_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SANDBOX_DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="SANDBOX_DATABASE_URL"):
        _sandbox_url()


def test_sandbox_url_normalises_driver(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "SANDBOX_DATABASE_URL",
        "postgresql+psycopg://sandbox@host:5432/actionsemantics",
    )
    assert _sandbox_url() == "postgresql://sandbox@host:5432/actionsemantics"
