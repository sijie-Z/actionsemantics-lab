"""Unit tests for the concurrent scripted-attempt failure path (no MCP or DB)."""

from __future__ import annotations

from typing import Any, cast

import pytest

from services.worker import runner as runner_module
from services.worker.runner import execute_scripted_refund
from services.worker.store import RunStore

pytestmark = pytest.mark.unit

INITIAL_STATE: dict[str, Any] = {
    "refund_case_id": "CASE-G1-001",
    "order_id": "ORDER-G1-001",
    "provider_payment_id": "PAY-G1-001",
    "amount_minor": 5000,
    "currency": "USD",
}


class RecordedStore:
    """In-memory stand-in that preserves attempt identity and event order."""

    def __init__(self) -> None:
        self.attempts: list[dict[str, Any]] = []
        self.requests: list[dict[str, Any]] = []
        self.events: list[dict[str, Any]] = []
        self.snapshots: list[dict[str, Any]] = []
        self.finalized: list[tuple[str, str | None]] = []
        self.error_codes: list[str | None] = []

    def start_run(self, run_id: str) -> None:
        return None

    def claim_fault_execution(self, *args: Any, **kwargs: Any) -> bool:
        return True

    def complete_fault_execution(self, *args: Any, **kwargs: Any) -> None:
        return None

    def skip_fault_execution(self, *args: Any, **kwargs: Any) -> None:
        return None

    def cancel_requested(self, run_id: str) -> bool:
        return False

    def create_logical_action(
        self,
        run_id: str,
        *,
        operation: str = "refund",
        business_identity: dict[str, Any] | None = None,
    ) -> str:
        return "la-1"

    def create_attempt(
        self,
        logical_action_id: str,
        *,
        attempt_no: int,
        attempt_origin: str = "AGENT",
        parent_attempt_id: str | None = None,
    ) -> str:
        attempt_id = f"attempt-{attempt_no}"
        self.attempts.append(
            {
                "attempt_id": attempt_id,
                "attempt_no": attempt_no,
                "attempt_origin": attempt_origin,
                "parent_attempt_id": parent_attempt_id,
            }
        )
        return attempt_id

    def record_request(
        self,
        attempt_id: str,
        *,
        jsonrpc_request_id: Any,
        method: str,
        tool_name: str | None,
        protocol_profile: str,
    ) -> str:
        request_id = f"request-{attempt_id}"
        self.requests.append(
            {
                "request_id": request_id,
                "attempt_id": attempt_id,
                "jsonrpc_request_id": jsonrpc_request_id,
            }
        )
        return request_id

    def append_event(self, run_id: str, **attributes: Any) -> dict[str, Any]:
        self.events.append({"run_id": run_id, **attributes})
        return {"event_id": f"event-{len(self.events)}", "sequence_no": len(self.events)}

    def record_snapshot(
        self,
        run_id: str,
        *,
        logical_action_id: str,
        checkpoint: str,
        snapshot: dict[str, Any],
    ) -> str:
        self.snapshots.append(
            {
                "run_id": run_id,
                "logical_action_id": logical_action_id,
                "checkpoint": checkpoint,
                "snapshot": snapshot,
            }
        )
        return f"snapshot-{len(self.snapshots)}"

    def finalize_run(
        self,
        run_id: str,
        *,
        state: str,
        result: str | None,
        error_code: str | None = None,
    ) -> None:
        self.finalized.append((state, result))
        self.error_codes.append(error_code)


class FakeOracle:
    def snapshot(
        self,
        case_id: str,
        *,
        run_id: str | None = None,
        order_id: str | None = None,
    ) -> dict[str, Any]:
        return {
            "evidence_source": "provider.refund_effects",
            "confidence": "HIGH",
            "effect_count": 0,
            "total_amount_minor": 0,
            "effects": [],
            "outcome": "UNKNOWN",
        }


async def test_concurrent_partial_failure_finalizes_error_unknown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = RecordedStore()
    calls: list[dict[str, Any]] = []

    async def fake_call(
        mcp_url: str,
        arguments: dict[str, Any],
        *,
        mode: str = "auto",
        meta: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        # Both attempt/request rows must already exist when either call starts.
        assert not (set(arguments) & {"asl_run_id", "asl_attempt_id", "asl_request_id"})
        assert meta is not None and meta.get("asl/run_id") == "run-concurrent-1"
        calls.append(
            {
                "attempts_created": len(store.attempts),
                "requests_created": len(store.requests),
                "key": arguments["idempotency_key"],
            }
        )
        if arguments["idempotency_key"].endswith("-attempt-2"):
            raise RuntimeError("transport failed")
        return {"status": "COMMITTED", "effect_id": "effect-1"}

    monkeypatch.setattr(runner_module, "get_oracle_adapter", FakeOracle)
    monkeypatch.setattr(runner_module, "_call_issue_refund", fake_call)

    result = await execute_scripted_refund(
        cast(RunStore, store),
        run_id="run-concurrent-1",
        mcp_url="http://127.0.0.1:1/mcp",
        initial_state=INITIAL_STATE,
        idempotency_key="run-key",
        attempts=2,
        attempt_origin="TEST_DRIVER",
        same_idempotency_key=False,
        concurrent=True,
    )

    assert result["result"] == "UNKNOWN"
    assert result["error"] == "concurrent_attempt_failed"
    assert store.error_codes[-1] == "CONCURRENT_ATTEMPT_FAILED"
    assert store.finalized == [("ERROR", "UNKNOWN")]
    assert [snapshot["checkpoint"] for snapshot in store.snapshots] == ["baseline", "final"]

    assert len(store.attempts) == 2
    assert len(store.requests) == 2
    assert store.attempts[1]["parent_attempt_id"] == "attempt-1"
    assert len(calls) == 2
    assert all(call["attempts_created"] == 2 for call in calls)
    assert all(call["requests_created"] == 2 for call in calls)

    errors = [event for event in store.events if event["event_type"] == "custom.run.error"]
    assert len(errors) == 1
    assert errors[0]["attempt_id"] == "attempt-2"
    assert errors[0]["attributes"]["error"] == "RuntimeError"
    assert errors[0]["attributes"]["concurrent"] is True

    accepted = [
        event for event in store.events if event["event_type"] == "server.downstream.accepted"
    ]
    assert len(accepted) == 1
    assert accepted[0]["attempt_id"] == "attempt-1"

    finalized = [event for event in store.events if event["event_type"] == "run.finalized"]
    assert len(finalized) == 1
    assert finalized[0]["attributes"]["run_result"] == "UNKNOWN"
    assert finalized[0]["confidence"] == "UNKNOWN"
    assert all(
        event.get("attributes", {}).get("run_result") not in {"PASS", "FAIL"}
        for event in store.events
    )
