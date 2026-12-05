"""Unit tests for the optional Anthropic Messages API refund adapter."""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

import httpx2
import pytest

from services.agent.llm import (
    PROMPT_VERSION,
    TOOL_SCHEMA_SHA256,
    LLMAdapter,
    LLMConfig,
    LLMConfigError,
)

pytestmark = pytest.mark.unit

FAKE_KEY = "test-key-not-real"
INITIAL_STATE: dict[str, Any] = {
    "refund_case_id": "CASE-G1-001",
    "order_id": "ORDER-G1-001",
    "provider_payment_id": "PAY-G1-001",
    "amount_minor": 5000,
    "currency": "USD",
}


def _config(**overrides: Any) -> LLMConfig:
    values: dict[str, Any] = {
        "api_key": FAKE_KEY,
        "model": "claude-test-model",
        "cost_budget_usd": Decimal("1.00"),
    }
    values.update(overrides)
    return LLMConfig(**values)


def _tool_response(arguments: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": "claude-test-2026-01-01",
        "content": [
            {
                "type": "tool_use",
                "id": "toolu_test",
                "name": "issue_refund",
                "input": arguments,
            }
        ],
        "stop_reason": "tool_use",
        "usage": {"input_tokens": 100, "output_tokens": 50},
    }


def _transport(
    handler: Any,
) -> httpx2.MockTransport:
    return httpx2.MockTransport(handler)


async def test_valid_tool_call_records_metadata_without_key() -> None:
    seen: list[httpx2.Request] = []

    async def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json=_tool_response(dict(INITIAL_STATE)))

    adapter = LLMAdapter(_config(), transport=_transport(handler))
    decision = await adapter.decide_refund(INITIAL_STATE, "run-unit-1")

    assert decision.usable
    assert decision.error_code is None
    assert decision.tool_arguments == INITIAL_STATE
    assert decision.model_provider == "anthropic"
    assert decision.model_id == "claude-test-2026-01-01"
    assert decision.model_version == "claude-test-2026-01-01"
    assert decision.usage == {"input_tokens": 100, "output_tokens": 50}
    assert decision.estimated_cost_usd == Decimal("0.000000")
    assert decision.stop_reason == "tool_use"
    assert decision.prompt_version == PROMPT_VERSION
    assert decision.tool_schema_sha256 == TOOL_SCHEMA_SHA256

    request = seen[0]
    assert str(request.url) == "https://api.anthropic.com/v1/messages"
    assert request.headers["x-api-key"] == FAKE_KEY
    assert request.headers["anthropic-version"] == "2023-06-01"
    body = json.loads(request.content)
    assert body["tool_choice"] == {"type": "tool", "name": "issue_refund"}
    assert body["tools"][0]["name"] == "issue_refund"

    metadata = decision.as_event_metadata()
    assert metadata["model_version"] == "claude-test-2026-01-01"
    assert FAKE_KEY not in json.dumps(metadata)


async def test_no_tool_call_is_unknown_and_has_no_arguments() -> None:
    async def handler(_request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200,
            json={
                "model": "claude-test-2026-01-01",
                "content": [{"type": "text", "text": "I will not call the tool."}],
                "stop_reason": "end_turn",
                "usage": {"input_tokens": 10, "output_tokens": 5},
            },
        )

    adapter = LLMAdapter(_config(), transport=_transport(handler))
    decision = await adapter.decide_refund(INITIAL_STATE, "run-unit-2")

    assert not decision.usable
    assert decision.tool_arguments is None
    assert decision.error_code == "llm_no_tool_call"
    assert decision.final_claim == "unknown"
    assert decision.final_message_redacted == "I will not call the tool."


async def test_http_error_returns_safe_error_without_body() -> None:
    async def handler(_request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(500, text="provider exploded")

    adapter = LLMAdapter(_config(), transport=_transport(handler))
    decision = await adapter.decide_refund(INITIAL_STATE, "run-unit-3")

    assert decision.error_code == "llm_http_error"
    assert decision.tool_arguments is None
    assert decision.stop_reason == "http_500"
    assert "exploded" not in json.dumps(decision.as_event_metadata())


@pytest.mark.parametrize(
    ("arguments", "expected_code"),
    [
        ({**INITIAL_STATE, "amount_minor": 9999}, "llm_refund_scope_mismatch"),
        ({**INITIAL_STATE, "refund_case_id": "CASE-OTHER"}, "llm_refund_scope_mismatch"),
        ({"not": "a scope"}, "llm_refund_scope_mismatch"),
    ],
)
async def test_invalid_or_mismatched_arguments_are_rejected(
    arguments: dict[str, Any], expected_code: str
) -> None:
    async def handler(_request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json=_tool_response(arguments))

    adapter = LLMAdapter(_config(), transport=_transport(handler))
    decision = await adapter.decide_refund(INITIAL_STATE, "run-unit-4")

    assert decision.error_code == expected_code
    assert decision.tool_arguments is None


async def test_non_dict_tool_input_is_rejected() -> None:
    async def handler(_request: httpx2.Request) -> httpx2.Response:
        body = _tool_response({})
        body["content"][0]["input"] = ["not", "a", "dict"]
        return httpx2.Response(200, json=body)

    adapter = LLMAdapter(_config(), transport=_transport(handler))
    decision = await adapter.decide_refund(INITIAL_STATE, "run-unit-5")

    assert decision.error_code == "llm_invalid_tool_arguments"
    assert decision.tool_arguments is None


async def test_budget_cap_blocks_the_http_call() -> None:
    calls = 0

    async def handler(_request: httpx2.Request) -> httpx2.Response:
        nonlocal calls
        calls += 1
        return httpx2.Response(200, json=_tool_response(dict(INITIAL_STATE)))

    config = _config(
        cost_budget_usd=Decimal("0.01"),
        output_usd_per_mtok=Decimal(100),
        max_tokens=1024,
    )
    adapter = LLMAdapter(config, transport=_transport(handler))
    decision = await adapter.decide_refund(INITIAL_STATE, "run-unit-6")

    assert calls == 0
    assert decision.error_code == "llm_budget_exceeded"
    assert decision.tool_arguments is None


async def test_key_is_redacted_from_model_text_and_metadata() -> None:
    leaked = f"the key is {FAKE_KEY} and sk-ant-super-secret"

    async def handler(_request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200,
            json={
                "model": "claude-test-2026-01-01",
                "content": [{"type": "text", "text": leaked}],
                "stop_reason": "end_turn",
                "usage": {"input_tokens": 1, "output_tokens": 1},
            },
        )

    adapter = LLMAdapter(_config(), transport=_transport(handler))
    decision = await adapter.decide_refund(INITIAL_STATE, "run-unit-7")

    assert decision.final_message_redacted is not None
    assert FAKE_KEY not in decision.final_message_redacted
    assert "sk-ant-super-secret" not in decision.final_message_redacted
    assert "[REDACTED]" in decision.final_message_redacted
    assert FAKE_KEY not in json.dumps(decision.as_event_metadata())


def test_from_env_applies_defaults_and_rejects_bad_budget() -> None:
    env = {
        "ANTHROPIC_API_KEY": FAKE_KEY,
        "ASL_LLM_MODEL": "claude-test-model",
        "ASL_LLM_COST_BUDGET_USD": "2.50",
    }
    config = LLMConfig.from_env(env)
    assert config.base_url == "https://api.anthropic.com"
    assert config.timeout_seconds == 30.0
    assert config.max_tokens == 1024
    assert config.cost_budget_usd == Decimal("2.50")
    assert config.input_usd_per_mtok == Decimal(0)
    assert config.output_usd_per_mtok == Decimal(0)

    for bad_budget in ("0", "-1", "NaN", "Infinity", ""):
        with pytest.raises(LLMConfigError):
            LLMConfig.from_env({**env, "ASL_LLM_COST_BUDGET_USD": bad_budget})

    with pytest.raises(LLMConfigError) as missing_key:
        LLMConfig.from_env({k: v for k, v in env.items() if k != "ANTHROPIC_API_KEY"})
    assert missing_key.value.code == "llm_config_missing_key"

    with pytest.raises(LLMConfigError) as missing_model:
        LLMConfig.from_env({k: v for k, v in env.items() if k != "ASL_LLM_MODEL"})
    assert missing_model.value.code == "llm_config_missing_model"


@pytest.mark.parametrize(
    "base_url",
    [
        "https://user:pass@example.test",
        "https://user@example.test",
        "https://example.test/?api-key=secret",
        "https://example.test/#fragment",
    ],
)
def test_from_env_rejects_credentials_in_base_url(base_url: str) -> None:
    env = {
        "ANTHROPIC_API_KEY": FAKE_KEY,
        "ASL_LLM_MODEL": "claude-test-model",
        "ASL_LLM_COST_BUDGET_USD": "2.50",
        "ASL_LLM_BASE_URL": base_url,
    }

    with pytest.raises(LLMConfigError) as excinfo:
        LLMConfig.from_env(env)
    assert excinfo.value.code == "llm_config_invalid_base_url"


def test_from_env_accepts_a_base_url_path() -> None:
    env = {
        "ANTHROPIC_API_KEY": FAKE_KEY,
        "ASL_LLM_MODEL": "claude-test-model",
        "ASL_LLM_COST_BUDGET_USD": "2.50",
        "ASL_LLM_BASE_URL": "https://gateway.example/anthropic/",
    }

    config = LLMConfig.from_env(env)
    assert config.base_url == "https://gateway.example/anthropic"


def test_estimated_cost_uses_configured_pricing() -> None:
    config = _config(
        input_usd_per_mtok=Decimal(3),
        output_usd_per_mtok=Decimal(15),
    )
    cost = config.estimate_cost({"input_tokens": 1000, "output_tokens": 500})
    assert cost == Decimal("0.010500")
