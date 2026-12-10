"""Provider outbox policy: backoff, failure classification and stable ids."""

from __future__ import annotations

import pytest

from services.payment_simulator.app import (
    RefundRequest,
    _outbox_failure_is_permanent,
    _outbox_retry_delay_seconds,
    _pre_job_rejection_event_id,
)
from services.runtime.component_evidence import EvidenceDeliveryError

pytestmark = pytest.mark.unit


def test_backoff_schedule_is_bounded_and_monotonic() -> None:
    delays = [_outbox_retry_delay_seconds(attempt, jitter=1.0) for attempt in range(1, 10)]
    assert delays == [1, 2, 4, 8, 16, 32, 60, 60, 60]


def test_backoff_jitter_stays_within_bounds() -> None:
    for attempt, base in enumerate((1, 2, 4, 8, 16, 32, 60), start=1):
        for _ in range(20):
            delay = _outbox_retry_delay_seconds(attempt)
            assert base * 0.8 - 1 <= delay <= base * 1.2 + 1


@pytest.mark.parametrize("status", [400, 401, 403, 404, 409, 422])
def test_client_errors_are_permanent_except_timeout_and_rate_limit(status: int) -> None:
    assert _outbox_failure_is_permanent(EvidenceDeliveryError("x", status_code=status)) is True


@pytest.mark.parametrize("status", [408, 429, 500, 502, 503])
def test_timeout_rate_limit_and_server_errors_are_transient(status: int) -> None:
    assert _outbox_failure_is_permanent(EvidenceDeliveryError("x", status_code=status)) is False


def test_transport_and_payload_failures_are_classified() -> None:
    assert (
        _outbox_failure_is_permanent(
            EvidenceDeliveryError("timeout", transport_error=True)
        )
        is False
    )
    assert _outbox_failure_is_permanent(EvidenceDeliveryError("payload is not an object")) is True


def _request(**overrides: object) -> RefundRequest:
    values: dict[str, object] = {
        "refund_case_id": "CASE-G1-001",
        "order_id": "ORDER-G1-001",
        "provider_payment_id": "PAY-G1-001",
        "amount_minor": 5000,
        "currency": "USD",
        "idempotency_key": "raw-secret-key",
        "run_id": "run-1",
        "asl_attempt_id": "attempt-1",
        "asl_mcp_request_id": "request-1",
        "asl_logical_action_id": "la-1",
    }
    values.update(overrides)
    return RefundRequest(**values)  # type: ignore[arg-type]


def test_rejection_event_id_is_stable_and_contains_no_raw_key() -> None:
    request = _request()
    first = _pre_job_rejection_event_id(
        request, code="REFUND_AMOUNT_EXCEEDS_CAPTURED", payload_hash="hash", key_digest="digest"
    )
    second = _pre_job_rejection_event_id(
        request, code="REFUND_AMOUNT_EXCEEDS_CAPTURED", payload_hash="hash", key_digest="digest"
    )
    assert first == second
    assert first.startswith("rejection:")
    assert "raw-secret-key" not in first

    other_code = _pre_job_rejection_event_id(
        request, code="INVALID_REFUND_CASE", payload_hash="hash", key_digest="digest"
    )
    other_attempt = _pre_job_rejection_event_id(
        _request(asl_attempt_id="attempt-2"),
        code="REFUND_AMOUNT_EXCEEDS_CAPTURED",
        payload_hash="hash",
        key_digest="digest",
    )
    assert len({first, other_code, other_attempt}) == 3
