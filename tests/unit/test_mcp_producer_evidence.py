"""Unit tests for MCP server producer evidence without a live MCP transport."""

from __future__ import annotations

import asyncio
from typing import Any, Self

import pytest

from services.mcp_refund_server import app as mcp_app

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
    def __init__(self) -> None:
        self.progress: list[tuple[float, float | None, str | None]] = []

    async def report_progress(
        self, progress: float, total: float | None = None, message: str | None = None
    ) -> None:
        self.progress.append((progress, total, message))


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
    ctx: Any = _FakeContext()

    result = await mcp_app.issue_refund(
        ctx,
        refund_case_id="CASE-G1-001",
        order_id="ORDER-G1-001",
        provider_payment_id="PAY-G1-001",
        amount_minor=5000,
        currency="USD",
        asl_run_id="run-1",
        asl_component_url="http://127.0.0.1:1234/internal/run-events/run-1",
        asl_component_token="test-server-token",
        asl_attempt_id="8f38f6de-3f79-4d40-8f95-4c1f4f6a4b1d",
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
    ctx: Any = _FakeContext()

    with pytest.raises(asyncio.CancelledError):
        await mcp_app.issue_refund(
            ctx,
            refund_case_id="CASE-G1-001",
            order_id="ORDER-G1-001",
            provider_payment_id="PAY-G1-001",
            amount_minor=5000,
            currency="USD",
            asl_run_id="run-1",
            asl_component_url="http://127.0.0.1:1234/internal/run-events/run-1",
            asl_component_token="test-server-token",
            asl_attempt_id="8f38f6de-3f79-4d40-8f95-4c1f4f6a4b1d",
        )

    assert [item["event_type"] for item in emitted] == ["server.execution.accepted"]
    assert len(cancellation_posts) == 1
    cancellation = cancellation_posts[0]
    assert cancellation["event_type"] == "server.execution.cancel_observed"
    assert cancellation["server_execution_id"] == emitted[0]["server_execution_id"]
    assert cancellation["attributes"]["phase"] == "handler_cancelled"


async def test_payment_token_is_not_forwarded_to_the_target_server() -> None:
    """The tool schema has no provider-capability argument at all."""
    import inspect

    signature = inspect.signature(mcp_app.issue_refund)
    assert "asl_payment_component_token" not in signature.parameters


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
    ctx: Any = _FakeContext()

    task = asyncio.create_task(
        mcp_app.issue_refund(
            ctx,
            refund_case_id="CASE-G1-001",
            order_id="ORDER-G1-001",
            provider_payment_id="PAY-G1-001",
            amount_minor=5000,
            currency="USD",
            hold_after_accepted_ms=5000,
            asl_run_id="run-1",
            asl_component_url="http://127.0.0.1:1234/internal/run-events/run-1",
            asl_component_token="test-server-token",
            asl_attempt_id="8f38f6de-3f79-4d40-8f95-4c1f4f6a4b1d",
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
