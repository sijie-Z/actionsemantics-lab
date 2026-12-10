"""Unit tests for MCP server producer evidence without a live MCP transport."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any, Self

import pytest
from starlette.requests import Request

from services.mcp_refund_server import app as mcp_app
from services.runtime.mcp_identity import identity_meta

pytestmark = pytest.mark.unit

PAYMENT_RESPONSE = {
    "provider_operation_id": "op-1",
    "refund_case_id": "CASE-G1-001",
    "status": "ACCEPTED",
    "accepted_at": "2026-12-05T10:00:00+00:00",
}


class _FakeResponse:
    status_code = 201

    @staticmethod
    def json() -> dict[str, Any]:
        return dict(PAYMENT_RESPONSE)


class _CommittedResponse(_FakeResponse):
    @staticmethod
    def json() -> dict[str, Any]:
        return {**PAYMENT_RESPONSE, "status": "COMMITTED"}


class _FakeContext:
    def __init__(self, *, meta: dict[str, str] | None = None) -> None:
        self.progress: list[tuple[float, float | None, str | None]] = []
        self.request_context = SimpleNamespace(meta=meta or {})

    async def report_progress(
        self, progress: float, total: float | None = None, message: str | None = None
    ) -> None:
        self.progress.append((progress, total, message))


@pytest.fixture(autouse=True)
def _clear_run_contexts() -> Any:
    mcp_app._clear_run_contexts()
    yield
    mcp_app._clear_run_contexts()


def _register_evidence(run_id: str) -> None:
    mcp_app.register_run_context(
        run_id,
        evidence_url=f"http://127.0.0.1:1234/internal/run-events/{run_id}",
        evidence_token="test-server-token",
    )


class _PaymentClient:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def post(self, *_args: Any, **_kwargs: Any) -> _FakeResponse:
        return _FakeResponse()


class _CancellingClient(_PaymentClient):
    async def post(self, *_args: Any, **_kwargs: Any) -> _FakeResponse:
        raise asyncio.CancelledError


class _NonJsonResponse(_FakeResponse):
    status_code = 502

    @staticmethod
    def json() -> dict[str, Any]:
        raise ValueError("not JSON")


class _NonJsonClient(_PaymentClient):
    async def post(self, *_args: Any, **_kwargs: Any) -> _NonJsonResponse:
        return _NonJsonResponse()


async def test_non_json_downstream_failure_still_emits_rejection_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    emitted: list[dict[str, Any]] = []

    async def fake_post(_url: str, _token: str, payload: dict[str, Any]) -> dict[str, Any]:
        emitted.append(payload)
        return {"accepted": True, "duplicate": False}

    monkeypatch.delenv("ASL_COMPONENT_EVIDENCE_BASE_URL", raising=False)
    monkeypatch.setattr(mcp_app, "_post_component_event", fake_post)
    monkeypatch.setattr(mcp_app, "_validate_business_case", lambda *args: None)
    monkeypatch.setattr(mcp_app.httpx2, "AsyncClient", _NonJsonClient)
    _register_evidence("run-1")
    ctx: Any = _FakeContext(meta=identity_meta(run_id="run-1", attempt_id="attempt-1"))

    result = await mcp_app.issue_refund(
        ctx,
        refund_case_id="CASE-G1-001",
        order_id="ORDER-G1-001",
        provider_payment_id="PAY-G1-001",
        amount_minor=5000,
        currency="USD",
    )

    assert result["status"] == "ERROR"
    assert result["error"] == "HTTP_502"
    event_types = [item["event_type"] for item in emitted]
    assert "custom.server.downstream.rejected" in event_types
    assert "server.response.started" in event_types


async def test_cancelled_handler_emits_cancel_observation_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    emitted: list[dict[str, Any]] = []
    cancellation_posts: list[dict[str, Any]] = []

    async def fake_post(_url: str, _token: str, payload: dict[str, Any]) -> dict[str, Any]:
        emitted.append(payload)
        return {"accepted": True, "duplicate": False}

    def fake_sync_post(
        _url: str, _token: str, payload: dict[str, Any], **_kwargs: Any
    ) -> dict[str, Any]:
        cancellation_posts.append(payload)
        return {"accepted": True, "duplicate": False}

    monkeypatch.delenv("ASL_COMPONENT_EVIDENCE_BASE_URL", raising=False)
    monkeypatch.setattr(mcp_app, "_post_component_event", fake_post)
    monkeypatch.setattr(mcp_app, "post_evidence", fake_sync_post)
    monkeypatch.setattr(mcp_app, "_validate_business_case", lambda *args: None)
    monkeypatch.setattr(mcp_app.httpx2, "AsyncClient", _CancellingClient)
    _register_evidence("run-1")
    ctx: Any = _FakeContext(meta=identity_meta(run_id="run-1", attempt_id="attempt-1"))

    with pytest.raises(asyncio.CancelledError):
        await mcp_app.issue_refund(
            ctx,
            refund_case_id="CASE-G1-001",
            order_id="ORDER-G1-001",
            provider_payment_id="PAY-G1-001",
            amount_minor=5000,
            currency="USD",
        )

    assert [item["event_type"] for item in emitted] == ["server.execution.accepted"]
    assert len(cancellation_posts) == 1
    cancellation = cancellation_posts[0]
    assert cancellation["event_type"] == "server.execution.cancel_observed"
    assert cancellation["server_execution_id"] == emitted[0]["server_execution_id"]
    assert cancellation["attributes"]["phase"] == "handler_cancelled"


async def test_payment_token_is_not_forwarded_to_the_target_server() -> None:
    """No capability or correlation field leaks into the tool's business schema."""
    import inspect

    signature = inspect.signature(mcp_app.issue_refund)
    forbidden = {
        "asl_payment_component_token",
        "asl_run_id",
        "asl_attempt_id",
        "asl_request_id",
        "asl_logical_action_id",
        "asl_component_url",
        "asl_component_token",
    }
    assert not (forbidden & set(signature.parameters))


class _CommittedClient(_PaymentClient):
    async def post(self, *_args: Any, **_kwargs: Any) -> _CommittedResponse:
        return _CommittedResponse()


async def test_committed_job_reports_accepted_and_committed_progress(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ASL_COMPONENT_EVIDENCE_BASE_URL", raising=False)
    monkeypatch.setattr(mcp_app, "_validate_business_case", lambda *args: None)
    monkeypatch.setattr(mcp_app.httpx2, "AsyncClient", _CommittedClient)
    ctx: Any = _FakeContext()

    result = await mcp_app.issue_refund(
        ctx,
        refund_case_id="CASE-G1-001",
        order_id="ORDER-G1-001",
        provider_payment_id="PAY-G1-001",
        amount_minor=5000,
        currency="USD",
    )

    assert result["status"] == "COMMITTED"
    assert [message for _progress, _total, message in ctx.progress] == [
        "accepted",
        "committed",
    ]


async def test_cancelled_sse_handler_cancels_the_durable_provider_job(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    emitted: list[dict[str, Any]] = []
    cancellation_posts: list[dict[str, Any]] = []
    cancel_calls: list[tuple[str, str | None]] = []

    async def fake_post(_url: str, _token: str, payload: dict[str, Any]) -> dict[str, Any]:
        emitted.append(payload)
        return {"accepted": True, "duplicate": False}

    def fake_sync_post(
        _url: str, _token: str, payload: dict[str, Any], **_kwargs: Any
    ) -> dict[str, Any]:
        cancellation_posts.append(payload)
        return {"accepted": True, "duplicate": False}

    def fake_cancel(operation_id: str, run_id: str | None) -> tuple[int, str | None]:
        cancel_calls.append((operation_id, run_id))
        return 200, "CANCELLED_BEFORE_COMMIT"

    monkeypatch.delenv("ASL_COMPONENT_EVIDENCE_BASE_URL", raising=False)
    monkeypatch.setattr(mcp_app, "_post_component_event", fake_post)
    monkeypatch.setattr(mcp_app, "post_evidence", fake_sync_post)
    monkeypatch.setattr(mcp_app, "_cancel_provider_job", fake_cancel)
    monkeypatch.setattr(mcp_app, "_validate_business_case", lambda *args: None)
    monkeypatch.setattr(mcp_app.httpx2, "AsyncClient", _PaymentClient)
    _register_evidence("run-1")
    ctx: Any = _FakeContext(meta=identity_meta(run_id="run-1", attempt_id="attempt-1"))

    task = asyncio.create_task(
        mcp_app.issue_refund(
            ctx,
            refund_case_id="CASE-G1-001",
            order_id="ORDER-G1-001",
            provider_payment_id="PAY-G1-001",
            amount_minor=5000,
            currency="USD",
            hold_after_accepted_ms=5000,
        )
    )
    for _ in range(200):
        if ctx.progress:
            break
        await asyncio.sleep(0.01)
    assert [message for _progress, _total, message in ctx.progress] == ["accepted"]
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert cancel_calls == [("op-1", "run-1")]
    cancellation = next(
        payload
        for payload in cancellation_posts
        if payload["event_type"] == "server.execution.cancel_observed"
    )
    attributes = cancellation["attributes"]
    assert attributes["provider_operation_id"] == "op-1"
    assert attributes["provider_cancel_status"] == "CANCELLED_BEFORE_COMMIT"
    assert attributes["post_commit"] is False
    assert attributes["cancellation_is_not_rollback"] is False


def _control_request(body: dict[str, Any], token: str | None = None) -> Request:
    headers = [(b"content-type", b"application/json")]
    if token is not None:
        headers.append((b"authorization", f"Bearer {token}".encode()))
    raw = json.dumps(body).encode("utf-8")

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": raw, "more_body": False}

    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/internal/v1/run-context",
            "headers": headers,
        },
        receive,
    )


async def test_control_route_requires_configured_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ASL_MCP_CONTROL_TOKEN", raising=False)
    response = await mcp_app._register_run_context_route(_control_request({}))
    assert response.status_code == 503


async def test_control_route_rejects_wrong_bearer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ASL_MCP_CONTROL_TOKEN", "control-secret")
    body = {
        "run_id": "run-1",
        "evidence_url": "http://127.0.0.1:1234/internal/run-events/run-1",
        "token": "evidence-token",
    }
    response = await mcp_app._register_run_context_route(_control_request(body, "wrong"))
    assert response.status_code == 401
    assert mcp_app._lookup_run_context("run-1") is None


async def test_control_route_registers_and_expires_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ASL_MCP_CONTROL_TOKEN", "control-secret")
    body = {
        "run_id": "run-1",
        "evidence_url": "http://127.0.0.1:1234/internal/run-events/run-1",
        "token": "evidence-token",
    }
    response = await mcp_app._register_run_context_route(_control_request(body, "control-secret"))
    assert response.status_code == 200
    context = mcp_app._lookup_run_context("run-1")
    assert context is not None
    assert context.evidence_token == "evidence-token"

    real_monotonic = mcp_app.time.monotonic
    monkeypatch.setattr(mcp_app.time, "monotonic", lambda: real_monotonic() + 10_000_000)
    assert mcp_app._lookup_run_context("run-1") is None


async def test_control_route_validates_evidence_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ASL_MCP_CONTROL_TOKEN", "control-secret")
    body = {
        "run_id": "run-1",
        "evidence_url": "https://example.com/steal",
        "token": "evidence-token",
    }
    response = await mcp_app._register_run_context_route(_control_request(body, "control-secret"))
    assert response.status_code == 422
    assert mcp_app._lookup_run_context("run-1") is None
