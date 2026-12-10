"""Unscoped (missing/invalid run id) access fails closed under isolation."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from services.mcp_refund_server.app import _business_url, _read_model_url
from services.oracle.reader import OracleReader
from services.payment_simulator.app import RefundRequest, create_refund

RUN_ID = "88888888-8888-4888-8888-888888888888"
RUN_DB_NAME = "asl_run_" + RUN_ID.replace("-", "")
SHARED = "postgresql://asl_control@host:5432/actionsemantics"


@pytest.fixture(autouse=True)
def env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BUSINESS_DATABASE_URL", SHARED)
    monkeypatch.setenv("BUSINESS_READ_MODEL_DATABASE_URL", SHARED)
    monkeypatch.setenv("ORACLE_DATABASE_URL", SHARED)
    monkeypatch.setenv("PAYMENT_DATABASE_URL", SHARED)
    monkeypatch.delenv("ASL_RUN_DB_PROFILE", raising=False)


def _refund_request(run_id: str | None) -> RefundRequest:
    return RefundRequest(
        refund_case_id="CASE-G1-001",
        order_id="ORDER-G1-001",
        provider_payment_id="PAY-G1-001",
        amount_minor=5000,
        currency="USD",
        idempotency_key="idem-1",
        run_id=run_id,
    )


def test_shared_profile_allows_unscoped_resolution() -> None:
    assert _business_url(None) == SHARED
    assert _business_url("not-a-uuid") == SHARED
    assert _read_model_url(None) == SHARED


def test_database_profile_rejects_missing_or_malformed_run_ids(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ASL_RUN_DB_PROFILE", "database")
    for run_id in (None, "", "not-a-uuid"):
        with pytest.raises(RuntimeError, match="RUN_DB_REQUIRED"):
            _business_url(run_id)
        with pytest.raises(RuntimeError, match="RUN_DB_REQUIRED"):
            _read_model_url(run_id)
    assert _business_url(RUN_ID) == f"postgresql://asl_control@host:5432/{RUN_DB_NAME}"


def test_oracle_returns_unknown_without_a_scoped_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ASL_RUN_DB_PROFILE", "database")
    reader = OracleReader()
    for run_id in (None, "not-a-uuid"):
        snapshot = reader.snapshot("CASE-G1-001", run_id=run_id)
        assert snapshot["outcome"] == "UNKNOWN"
        assert snapshot["error_code"] == "RUN_DB_REQUIRED"


def test_payment_rejects_missing_or_malformed_run_ids(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ASL_RUN_DB_PROFILE", "database")
    for run_id in (None, "", "not-a-uuid"):
        with pytest.raises(HTTPException) as rejected:
            create_refund(_refund_request(run_id))
        assert rejected.value.status_code == 422
        assert rejected.value.detail == "RUN_DB_REQUIRED"
