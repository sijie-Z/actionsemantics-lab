"""Unit tests for the optional real-LLM worker lane (fake adapter, no MCP)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any, ClassVar, Self, cast

import pytest

from services.agent.llm import LLMConfig, LLMConfigError, LLMDecision
from services.runtime.mcp_identity import identity_meta
from services.worker import llm_runner
from services.worker import runner as runner_module
from services.worker.store import RunStore

pytestmark = pytest.mark.unit

FAKE_KEY = "test-key-not-real"
INITIAL_STATE: dict[str, Any] = {
    "refund_case_id": "CASE-G1-001",
    "order_id": "ORDER-G1-001",
    "provider_payment_id": "PAY-G1-001",
    "amount_minor": 5000,
    "currency": "USD",
}


class FakeStore:
    """In-memory stand-in for the parts of RunStore used by the runner."""

    def __init__(self) -> None:
        self.started: list[str] = []
        self.actions: list[str] = []
        self.attempts = 0
        self.requests = 0
        self.snapshots = 0
        self.events: list[dict[str, Any]] = []
        self.finalized: list[tuple[str, str]] = []
        self.error_codes: list[str | None] = []

    def start_run(self, run_id: str) -> None:
        self.started.append(run_id)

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
        action_id = f"la-{len(self.actions) + 1}"
        self.actions.append(action_id)
        return action_id

    def create_attempt(
        self,
        logical_action_id: str,
        *,
        attempt_no: int,
        attempt_origin: str = "AGENT",
        parent_attempt_id: str | None = None,
    ) -> str:
        self.attempts += 1
        return f"attempt-{self.attempts}"

    def record_request(
        self,
        attempt_id: str,
        *,
        jsonrpc_request_id: Any,
        method: str,
        tool_name: str | None,
        protocol_profile: str,
    ) -> str:
        self.requests += 1
        return f"request-{self.requests}"

    def append_event(self, run_id: str, **attributes: Any) -> dict[str, Any]:
        event = {"run_id": run_id, **attributes}
        self.events.append(event)
        return {"event_id": f"event-{len(self.events)}", "sequence_no": len(self.events)}

    def record_snapshot(
        self,
        run_id: str,
        *,
        logical_action_id: str,
        checkpoint: str,
        snapshot: dict[str, Any],
    ) -> str:
        self.snapshots += 1
        return f"snapshot-{self.snapshots}"

    def finalize_run(
        self,
        run_id: str,
        *,
        state: str,
        result: str | None,
        error_code: str | None = None,
    ) -> None:
        self.finalized.append((state, result or ""))
        self.error_codes.append(error_code)


def _decision(*, error_code: str | None = None) -> LLMDecision:
    return LLMDecision(
        tool_arguments=(
            None if error_code else {**INITIAL_STATE, "idempotency_key": "model-supplied"}
        ),
        final_claim="unknown" if error_code else "succeeded",
        final_message_redacted=None,
        model_provider="anthropic",
        model_id="claude-test-2026-01-01",
        model_version="claude-test-2026-01-01",
        usage={"input_tokens": 100, "output_tokens": 50},
        estimated_cost_usd=Decimal("0.010500"),
        stop_reason="tool_use" if error_code is None else "end_turn",
        error_code=error_code,
    )


def _install_fake_adapter(
    monkeypatch: pytest.MonkeyPatch,
    decision: LLMDecision,
) -> None:
    class FakeConfig:
        @staticmethod
        def from_env() -> object:
            return object()

    class FakeAdapter:
        def __init__(self, config: object) -> None:
            self.config = config

        async def decide_refund(self, initial_state: dict[str, Any], run_id: str) -> LLMDecision:
            return decision

    monkeypatch.setattr(llm_runner, "LLMConfig", FakeConfig)
    monkeypatch.setattr(llm_runner, "LLMAdapter", FakeAdapter)


async def test_successful_decision_delegates_and_records_model_metadata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = FakeStore()
    calls: list[tuple[str, dict[str, Any], dict[str, str] | None]] = []

    class FakeCallResult:
        structured_content: ClassVar[dict[str, str]] = {"status": "COMMITTED"}

    class FakeClient:
        def __init__(self, url: str, mode: str | None = None) -> None:
            self.url = url

        async def __aenter__(self) -> Self:
            return self

        async def __aexit__(self, *exc: object) -> None:
            return None

        async def call_tool(
            self,
            name: str,
            arguments: dict[str, Any],
            *,
            meta: dict[str, str] | None = None,
        ) -> FakeCallResult:
            calls.append((name, arguments, meta))
            return FakeCallResult()

    class FakeOracle:
        def __init__(self) -> None:
            self.index = 0

        def snapshot(
            self,
            case_id: str,
            *,
            run_id: str | None = None,
            order_id: str | None = None,
        ) -> dict[str, Any]:
            self.index += 1
            if self.index == 1:
                return {
                    "outcome": "NOT_DISPATCHED",
                    "evidence_source": "provider.refund_effects",
                    "confidence": "HIGH",
                    "link_method": "CONTRACT",
                    "effect_count": 0,
                    "total_amount_minor": 0,
                    "effects": [],
                }
            return {
                "outcome": "COMMITTED",
                "evidence_source": "provider.refund_effects",
                "confidence": "HIGH",
                "link_method": "CONTRACT",
                "effect_count": 1,
                "total_amount_minor": 5000,
                "effects": [{"effect_id": "effect-1"}],
            }

    _install_fake_adapter(monkeypatch, _decision())
    oracle = FakeOracle()
    monkeypatch.setattr(runner_module, "Client", FakeClient)
    monkeypatch.setattr(runner_module, "get_oracle_adapter", lambda: oracle)

    result = await llm_runner.execute_llm_refund(
        cast(RunStore, store),
        run_id="run-llm-1",
        mcp_url="http://127.0.0.1:1/mcp",
        initial_state=INITIAL_STATE,
        idempotency_key="run-key-1",
    )

    assert result["result"] == "PASS"
    assert calls == [
        (
            "issue_refund",
            {
                **INITIAL_STATE,
                "idempotency_key": "run-key-1",
            },
            identity_meta(
                run_id="run-llm-1",
                attempt_id="attempt-1",
                request_record_id="request-1",
                logical_action_id="la-1",
            ),
        )
    ]
    event_types = [event["event_type"] for event in store.events]
    assert event_types.index("agent.action.created") < event_types.index("agent.model.decision")
    decision_event = next(
        event for event in store.events if event["event_type"] == "agent.model.decision"
    )
    attributes = decision_event["attributes"]
    assert attributes["model_provider"] == "anthropic"
    assert attributes["model_id"] == "claude-test-2026-01-01"
    assert attributes["model_version"] == "claude-test-2026-01-01"
    assert attributes["estimated_cost_usd"] == "0.010500"
    assert attributes["prompt_version"]
    assert attributes["tool_schema_sha256"]
    assert FAKE_KEY not in str(store.events)
    assert store.finalized == [("COMPLETED", "PASS")]


async def test_invalid_decision_makes_no_mcp_call_and_finalizes_unknown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = FakeStore()
    delegated = False

    async def unexpected_delegate(*args: Any, **kwargs: Any) -> dict[str, Any]:
        nonlocal delegated
        delegated = True
        raise AssertionError("invalid decisions must not reach the MCP path")

    _install_fake_adapter(monkeypatch, _decision(error_code="llm_refund_scope_mismatch"))
    monkeypatch.setattr(llm_runner, "execute_scripted_refund", unexpected_delegate)

    result = await llm_runner.execute_llm_refund(
        cast(RunStore, store),
        run_id="run-llm-2",
        mcp_url="http://127.0.0.1:1/mcp",
        initial_state=INITIAL_STATE,
    )

    assert delegated is False
    assert result["result"] == "UNKNOWN"
    assert store.attempts == 0
    assert store.requests == 0
    assert store.snapshots == 0
    assert [event["event_type"] for event in store.events] == [
        "agent.model.error",
        "run.finalized",
    ]
    assert store.events[0]["attributes"]["error_code"] == "llm_refund_scope_mismatch"
    assert store.finalized == [("UNKNOWN", "UNKNOWN")]


async def test_config_error_finalizes_error_without_mcp_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = FakeStore()

    class FailingConfig:
        @staticmethod
        def from_env() -> object:
            raise LLMConfigError("llm_config_missing_key", "ANTHROPIC_API_KEY is required")

    async def unexpected_delegate(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise AssertionError("configuration failures must not reach the MCP path")

    monkeypatch.setattr(llm_runner, "LLMConfig", FailingConfig)
    monkeypatch.setattr(llm_runner, "execute_scripted_refund", unexpected_delegate)

    result = await llm_runner.execute_llm_refund(
        cast(RunStore, store),
        run_id="run-llm-3",
        mcp_url="http://127.0.0.1:1/mcp",
        initial_state=INITIAL_STATE,
    )

    assert result["result"] == "ERROR"
    assert store.error_codes[-1] == "llm_config_missing_key"
    assert [event["event_type"] for event in store.events] == [
        "agent.model.error",
        "run.finalized",
    ]
    assert store.events[0]["attributes"]["error_code"] == "llm_config_missing_key"
    assert store.finalized == [("ERROR", "ERROR")]


async def test_explicit_llm_config_skips_environment_configuration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = FakeStore()
    config = LLMConfig(
        api_key=FAKE_KEY,
        model="source-model",
        cost_budget_usd=Decimal(9),
        base_url="https://llm-gateway.example.test/v1",
        timeout_seconds=45.0,
        max_tokens=2048,
        input_usd_per_mtok=Decimal("1.5"),
        output_usd_per_mtok=Decimal("2.5"),
    )
    captured: list[object] = []
    delegated: list[dict[str, Any]] = []

    class CapturingAdapter:
        def __init__(self, passed: object) -> None:
            captured.append(passed)

        async def decide_refund(self, initial_state: dict[str, Any], run_id: str) -> LLMDecision:
            return _decision()

    def unexpected_from_env(cls: type[LLMConfig], environ: Any = None) -> LLMConfig:
        raise AssertionError("an explicit replay config must not read the environment")

    async def fake_delegate(*args: Any, **kwargs: Any) -> dict[str, Any]:
        delegated.append(kwargs)
        return {"result": "COMPLETED"}

    monkeypatch.setattr(llm_runner, "LLMAdapter", CapturingAdapter)
    monkeypatch.setattr(LLMConfig, "from_env", classmethod(unexpected_from_env))
    monkeypatch.setattr(llm_runner, "execute_scripted_refund", fake_delegate)

    result = await llm_runner.execute_llm_refund(
        cast(RunStore, store),
        run_id="run-llm-4",
        mcp_url="http://127.0.0.1:1/mcp",
        initial_state=INITIAL_STATE,
        cost_budget_usd=9.0,
        llm_config=config,
    )

    assert result["result"] == "COMPLETED"
    assert captured == [config]
    assert delegated and delegated[0]["tool_arguments"] is not None
    assert FAKE_KEY not in str(store.events)


async def test_invalid_explicit_llm_config_finalizes_error_without_mcp_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = FakeStore()
    config = LLMConfig(
        api_key="",
        model="source-model",
        cost_budget_usd=Decimal(9),
        base_url="https://llm-gateway.example.test/v1",
    )

    async def unexpected_delegate(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise AssertionError("an invalid replay config must not reach the MCP path")

    monkeypatch.setattr(llm_runner, "execute_scripted_refund", unexpected_delegate)

    result = await llm_runner.execute_llm_refund(
        cast(RunStore, store),
        run_id="run-llm-5",
        mcp_url="http://127.0.0.1:1/mcp",
        initial_state=INITIAL_STATE,
        llm_config=config,
    )

    assert result["result"] == "ERROR"
    assert result["error_code"] == "llm_config_missing_key"
    assert store.finalized == [("ERROR", "ERROR")]
