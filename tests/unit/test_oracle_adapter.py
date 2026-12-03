"""P1 Oracle adapter interface, registry and HTTP adapter safety tests."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable

import httpx2
import pytest

from services.oracle.base import (
    REQUIRED_SNAPSHOT_KEYS,
    OracleAdapter,
    unknown_snapshot,
)
from services.oracle.http_adapter import (
    ERROR_INVALID_JSON,
    ERROR_INVALID_SNAPSHOT,
    ERROR_SCOPE_MISMATCH,
    ERROR_STATUS,
    ERROR_TRANSPORT,
    HttpOracleAdapter,
)
from services.oracle.reader import OracleReader, PostgresOracleAdapter
from services.oracle.registry import get_oracle_adapter

pytestmark = [pytest.mark.unit]

BASE_URL = "http://127.0.0.1:9000"
TOKEN = "super-secret-oracle-token"


@pytest.fixture(autouse=True)
def _oracle_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ASL_ORACLE_ADAPTER", "postgres")
    monkeypatch.setenv("ASL_ORACLE_HTTP_URL", BASE_URL)
    monkeypatch.setenv("ASL_ORACLE_HTTP_TOKEN", TOKEN)
    monkeypatch.setenv("ASL_ORACLE_HTTP_TIMEOUT_SECONDS", "2.5")
    monkeypatch.delenv("ASL_ORACLE_HTTP_ALLOWED_HOSTS", raising=False)


def _payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "outcome": "COMMITTED",
        "confidence": "HIGH",
        "effect_count": 1,
        "total_amount_minor": 5000,
        "observed_at": "2026-12-04T00:00:00+00:00",
        "evidence_source": "http_oracle.ledger",
        "query_version": "oracle-refund-v1",
        "effects": [{"effect_id": "effect-1", "amount_minor": 5000, "currency": "USD"}],
        "jobs": [],
        "currency": "USD",
    }
    payload.update(overrides)
    return payload


Handler = Callable[[httpx2.Request], httpx2.Response]


def _adapter(handler: Handler) -> HttpOracleAdapter:
    return HttpOracleAdapter(transport=httpx2.MockTransport(handler))


def _assert_safe_unknown(snapshot: dict[str, object], error_code: str) -> None:
    assert snapshot["outcome"] == "UNKNOWN"
    assert snapshot["confidence"] == "UNKNOWN"
    assert snapshot["effect_count"] == 0
    assert snapshot["total_amount_minor"] == 0
    assert snapshot["effects"] == []
    assert snapshot["evidence_source"] == "http_oracle.error"
    assert snapshot["error_code"] == error_code
    assert REQUIRED_SNAPSHOT_KEYS <= snapshot.keys()
    assert len(str(snapshot["snapshot_hash"])) == 64


def test_registry_default_is_postgres(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ASL_ORACLE_ADAPTER", raising=False)
    adapter = get_oracle_adapter()
    assert isinstance(adapter, PostgresOracleAdapter)
    assert isinstance(adapter, OracleAdapter)
    assert adapter.query_version == OracleReader.query_version
    assert PostgresOracleAdapter.adapter_name == "postgres"
    assert issubclass(PostgresOracleAdapter, OracleReader)


def test_registry_selects_http(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ASL_ORACLE_ADAPTER", " HTTP ")
    adapter = get_oracle_adapter()
    assert isinstance(adapter, HttpOracleAdapter)
    assert adapter.adapter_name == "http"
    assert adapter.query_version == "http-oracle-v1"


def test_registry_explicit_argument_overrides_env() -> None:
    assert isinstance(get_oracle_adapter("postgres"), PostgresOracleAdapter)


def test_registry_unknown_adapter_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ASL_ORACLE_ADAPTER", "sqlite")
    with pytest.raises(ValueError, match="ASL_ORACLE_ADAPTER"):
        get_oracle_adapter()


def test_url_policy_rejects_external_host() -> None:
    with pytest.raises(ValueError, match="ASL_ORACLE_HTTP_ALLOWED_HOSTS"):
        HttpOracleAdapter(base_url="http://oracle.example.com:9000")


def test_url_policy_rejects_embedded_credentials() -> None:
    with pytest.raises(ValueError, match="credentials") as excinfo:
        HttpOracleAdapter(base_url="http://user:hunter2@127.0.0.1:9000")
    assert "hunter2" not in str(excinfo.value)


def test_url_policy_rejects_non_http_scheme() -> None:
    with pytest.raises(ValueError, match="http or https"):
        HttpOracleAdapter(base_url="ftp://127.0.0.1:9000")


def test_url_policy_rejects_query_and_bad_port() -> None:
    with pytest.raises(ValueError, match="query or fragment"):
        HttpOracleAdapter(base_url="http://127.0.0.1:9000?target=elsewhere")
    with pytest.raises(ValueError, match="invalid port"):
        HttpOracleAdapter(base_url="http://127.0.0.1:not-a-port")


def test_url_policy_reads_allowed_hosts_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ASL_ORACLE_HTTP_ALLOWED_HOSTS", "oracle.internal")
    adapter = HttpOracleAdapter(base_url="http://ORACLE.INTERNAL.:9000")
    assert adapter.adapter_name == "http"
    # Literal loopback IPs remain valid even when the configured list is narrower.
    HttpOracleAdapter(base_url="http://127.0.0.1:9000")
    with pytest.raises(ValueError, match="ASL_ORACLE_HTTP_ALLOWED_HOSTS"):
        HttpOracleAdapter(base_url="http://other.internal:9000")


def test_http_url_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ASL_ORACLE_HTTP_URL", raising=False)
    with pytest.raises(ValueError, match="ASL_ORACLE_HTTP_URL"):
        HttpOracleAdapter()


@pytest.mark.parametrize("value", ["0", "-1", "nan", "inf", "not-a-number"])
def test_invalid_timeout_is_rejected(value: str) -> None:
    with pytest.raises(ValueError, match="ASL_ORACLE_HTTP_TIMEOUT_SECONDS"):
        HttpOracleAdapter(timeout_seconds=value)


def test_http_adapter_fetches_valid_snapshot() -> None:
    seen: dict[str, str | None] = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen["method"] = request.method
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        return httpx2.Response(200, json=_payload())

    snapshot = _adapter(handler).snapshot("CASE-1")
    assert seen["method"] == "GET"
    assert seen["url"] == f"{BASE_URL}/snapshot?refund_case_id=CASE-1"
    assert seen["auth"] == f"Bearer {TOKEN}"
    assert snapshot["refund_case_id"] == "CASE-1"
    assert snapshot["outcome"] == "COMMITTED"
    assert snapshot["confidence"] == "HIGH"
    assert snapshot["effect_count"] == 1
    assert snapshot["total_amount_minor"] == 5000
    assert snapshot["effects"][0]["effect_id"] == "effect-1"
    assert snapshot["adapter"] == "http"
    assert len(str(snapshot["snapshot_hash"])) == 64
    assert TOKEN not in json.dumps(snapshot)


def test_http_adapter_preserves_remote_snapshot_hash() -> None:
    snapshot = _adapter(
        lambda request: httpx2.Response(200, json=_payload(snapshot_hash="remote-hash"))
    ).snapshot("CASE-1")
    assert snapshot["snapshot_hash"] == "remote-hash"


def test_http_adapter_without_token_sends_no_authorization(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ASL_ORACLE_HTTP_TOKEN", raising=False)
    seen: dict[str, str | None] = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen["auth"] = request.headers.get("authorization")
        return httpx2.Response(200, json=_payload())

    snapshot = _adapter(handler).snapshot("CASE-1")
    assert seen["auth"] is None
    assert "Authorization" not in json.dumps(snapshot)


def test_http_adapter_normalizes_effects_for_worker_compatibility() -> None:
    payload = _payload(effects=[{"amount_minor": 5000}, "not-an-object"])
    snapshot = _adapter(lambda request: httpx2.Response(200, json=payload)).snapshot("CASE-1")
    assert snapshot["effects"] == [{"amount_minor": 5000, "effect_id": None}]


@pytest.mark.parametrize("missing", sorted(REQUIRED_SNAPSHOT_KEYS))
def test_http_adapter_missing_required_key_returns_unknown(missing: str) -> None:
    payload = _payload()
    payload.pop(missing)
    snapshot = _adapter(lambda request: httpx2.Response(200, json=payload)).snapshot("CASE-1")
    _assert_safe_unknown(snapshot, ERROR_INVALID_SNAPSHOT)
    assert TOKEN not in json.dumps(snapshot)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("effect_count", -1),
        ("effect_count", True),
        ("total_amount_minor", 1.5),
        ("total_amount_minor", "5000"),
        ("outcome", "MAYBE"),
        ("confidence", "CERTAIN"),
        ("observed_at", ""),
        ("evidence_source", ""),
        ("query_version", ""),
    ],
)
def test_http_adapter_bad_types_return_unknown(key: str, value: object) -> None:
    payload = _payload(**{key: value})
    snapshot = _adapter(lambda request: httpx2.Response(200, json=payload)).snapshot("CASE-1")
    _assert_safe_unknown(snapshot, ERROR_INVALID_SNAPSHOT)


def test_http_adapter_status_error_returns_unknown() -> None:
    snapshot = _adapter(lambda request: httpx2.Response(503, text="unavailable")).snapshot("CASE-1")
    _assert_safe_unknown(snapshot, ERROR_STATUS)
    assert snapshot["http_status"] == 503
    assert TOKEN not in json.dumps(snapshot)


def test_http_adapter_invalid_json_returns_unknown() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200, content=b"<html>not json</html>", headers={"content-type": "application/json"}
        )

    snapshot = _adapter(handler).snapshot("CASE-1")
    _assert_safe_unknown(snapshot, ERROR_INVALID_JSON)


def test_http_adapter_scope_mismatch_returns_unknown() -> None:
    snapshot = _adapter(
        lambda request: httpx2.Response(200, json=_payload(refund_case_id="CASE-OTHER"))
    ).snapshot("CASE-1")
    _assert_safe_unknown(snapshot, ERROR_SCOPE_MISMATCH)
    assert snapshot["refund_case_id"] == "CASE-1"


def test_http_adapter_transport_error_is_redacted(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING)

    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError(f"connection failed for token {TOKEN}")

    snapshot = _adapter(handler).snapshot("CASE-1")
    _assert_safe_unknown(snapshot, ERROR_TRANSPORT)
    assert snapshot["error_class"] == "ConnectError"
    assert TOKEN not in json.dumps(snapshot)
    assert TOKEN not in caplog.text
    assert "oracle_http_snapshot_failed" in caplog.text


def test_unknown_snapshot_never_claims_effects() -> None:
    snapshot = unknown_snapshot(
        "CASE-1",
        evidence_source="http_oracle.error",
        query_version="http-oracle-v1",
        error_code="ORACLE_HTTP_TRANSPORT_ERROR",
        error_class="ConnectError",
    )
    _assert_safe_unknown(snapshot, "ORACLE_HTTP_TRANSPORT_ERROR")
    assert snapshot["refund_case_id"] == "CASE-1"
    assert snapshot["jobs"] == []
    assert snapshot["currency"] is None


def test_http_adapter_sends_scope_and_preserves_order_run() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.update(dict(request.url.params))
        return httpx2.Response(
            200,
            json=_payload(run_id="run-1", order_id="ORDER-1"),
        )

    snapshot = _adapter(handler).snapshot(
        "CASE-1",
        run_id="run-1",
        order_id="ORDER-1",
    )
    assert seen == {
        "refund_case_id": "CASE-1",
        "run_id": "run-1",
        "order_id": "ORDER-1",
    }
    assert snapshot["run_id"] == "run-1"
    assert snapshot["order_id"] == "ORDER-1"
    assert snapshot["scope"] == {
        "refund_case_id": "CASE-1",
        "run_id": "run-1",
        "order_id": "ORDER-1",
    }
    assert snapshot["outcome"] == "COMMITTED"


@pytest.mark.parametrize(
    ("overrides", "run_id", "order_id"),
    [
        ({"order_id": "ORDER-OTHER"}, "run-1", "ORDER-1"),
        ({"run_id": "run-other"}, "run-1", "ORDER-1"),
    ],
)
def test_http_adapter_scope_mismatch_is_unknown(
    overrides: dict[str, object],
    run_id: str,
    order_id: str,
) -> None:
    snapshot = _adapter(lambda request: httpx2.Response(200, json=_payload(**overrides))).snapshot(
        "CASE-1", run_id=run_id, order_id=order_id
    )
    _assert_safe_unknown(snapshot, ERROR_SCOPE_MISMATCH)
    assert snapshot["run_id"] == run_id
    assert snapshot["order_id"] == order_id


def test_unknown_snapshot_keeps_scope_context() -> None:
    snapshot = unknown_snapshot(
        "CASE-1",
        run_id="run-1",
        order_id="ORDER-1",
        evidence_source="test.error",
        query_version="test-v1",
        error_code="TEST_ERROR",
    )
    assert snapshot["run_id"] == "run-1"
    assert snapshot["order_id"] == "ORDER-1"
    assert snapshot["scope"] == {
        "refund_case_id": "CASE-1",
        "run_id": "run-1",
        "order_id": "ORDER-1",
    }
    assert snapshot["outcome"] == "UNKNOWN"
    assert snapshot["confidence"] == "UNKNOWN"
