"""LLM replay restores behavior from the snapshot and pins the endpoint."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest

from services.agent.llm import (
    MODEL_PROVIDER,
    PROMPT_VERSION,
    TOOL_SCHEMA_SHA256,
    LLMConfig,
    LLMConfigError,
)

pytestmark = pytest.mark.unit

API_KEY = "test-replay-key-not-real"
ENDPOINT = "https://llm-gateway.example.test/v1"


def _source(**overrides: Any) -> dict[str, Any]:
    source: dict[str, Any] = {
        "provider": MODEL_PROVIDER,
        "model": "source-model",
        "base_url": ENDPOINT,
        "prompt_version": PROMPT_VERSION,
        "tool_schema_sha256": TOOL_SCHEMA_SHA256,
        "cost_budget_usd": "9",
        "parameters": {
            "max_tokens": 2048,
            "timeout_seconds": 45.0,
            "input_usd_per_mtok": "1.5",
            "output_usd_per_mtok": "2.5",
            "cost_budget_usd": "9",
        },
    }
    source.update(overrides)
    return source


def _env(**overrides: str) -> dict[str, str]:
    env = {
        "ANTHROPIC_API_KEY": API_KEY,
        "ASL_LLM_BASE_URL": ENDPOINT,
    }
    env.update(overrides)
    return env


def test_snapshot_behavior_is_restored_without_model_or_budget_env() -> None:
    config = LLMConfig.from_recorded(_source(), environ=_env())

    assert config.model == "source-model"
    assert config.base_url == ENDPOINT
    assert config.max_tokens == 2048
    assert config.timeout_seconds == 45.0
    assert config.cost_budget_usd == Decimal(9)
    assert config.input_usd_per_mtok == Decimal("1.5")
    assert config.output_usd_per_mtok == Decimal("2.5")
    assert config.api_key == API_KEY
    assert "ASL_LLM_MODEL" not in _env()
    assert "ASL_LLM_COST_BUDGET_USD" not in _env()


def test_explicit_budget_override_is_used() -> None:
    config = LLMConfig.from_recorded(_source(), environ=_env(), cost_budget_usd=7.25)

    assert config.cost_budget_usd == Decimal("7.25")


def test_parameters_budget_is_the_fallback_when_the_override_is_absent() -> None:
    source = _source(cost_budget_usd=None)
    source["parameters"]["cost_budget_usd"] = "3.50"

    config = LLMConfig.from_recorded(source, environ=_env())

    assert config.cost_budget_usd == Decimal("3.50")


def test_a_recorded_default_endpoint_matches_the_default_environment() -> None:
    source = _source(base_url="https://api.anthropic.com/")

    config = LLMConfig.from_recorded(source, environ={"ANTHROPIC_API_KEY": API_KEY})

    assert config.base_url == "https://api.anthropic.com"


def test_recorded_endpoint_must_match_the_configured_endpoint() -> None:
    with pytest.raises(LLMConfigError) as excinfo:
        LLMConfig.from_recorded(
            _source(),
            environ=_env(ASL_LLM_BASE_URL="https://other.example.test"),
        )

    assert excinfo.value.code == "llm_config_base_url_mismatch"


@pytest.mark.parametrize(
    ("field", "value", "code"),
    [
        ("provider", "another-provider", "llm_config_provider_changed"),
        ("prompt_version", "prompt-0", "llm_config_prompt_changed"),
        ("tool_schema_sha256", "0" * 64, "llm_config_tool_schema_changed"),
        ("model", "", "llm_config_missing_model"),
        ("model", None, "llm_config_missing_model"),
        ("base_url", None, "llm_config_missing_base_url"),
        ("base_url", "", "llm_config_missing_base_url"),
        ("parameters", None, "llm_config_missing_parameters"),
    ],
)
def test_code_identity_and_required_fields_fail_closed(field: str, value: Any, code: str) -> None:
    with pytest.raises(LLMConfigError) as excinfo:
        LLMConfig.from_recorded(_source(**{field: value}), environ=_env())

    assert excinfo.value.code == code


@pytest.mark.parametrize(
    ("base_url", "code"),
    [
        ("https://user:pass@example.test", "llm_config_invalid_base_url"),
        ("https://user@example.test", "llm_config_invalid_base_url"),
        ("https://example.test?token=1", "llm_config_invalid_base_url"),
        ("https://example.test#fragment", "llm_config_invalid_base_url"),
        ("http://example.test", "llm_config_insecure_base_url"),
    ],
)
def test_recorded_base_url_obeys_the_url_policy(base_url: str, code: str) -> None:
    with pytest.raises(LLMConfigError) as excinfo:
        LLMConfig.from_recorded(
            _source(base_url=base_url),
            environ=_env(ASL_LLM_BASE_URL=base_url),
        )

    assert excinfo.value.code == code


@pytest.mark.parametrize(
    ("parameter", "value", "code"),
    [
        ("max_tokens", 0, "llm_config_invalid_max_tokens"),
        ("max_tokens", "many", "llm_config_invalid_max_tokens"),
        ("max_tokens", 1.5, "llm_config_invalid_max_tokens"),
        ("max_tokens", True, "llm_config_invalid_max_tokens"),
        ("timeout_seconds", 0, "llm_config_invalid_timeout"),
        ("timeout_seconds", "inf", "llm_config_invalid_timeout"),
        ("input_usd_per_mtok", "-1", "llm_config_invalid_pricing"),
        ("output_usd_per_mtok", "nan", "llm_config_invalid_pricing"),
    ],
)
def test_invalid_recorded_parameters_are_rejected(parameter: str, value: Any, code: str) -> None:
    source = _source()
    source["parameters"][parameter] = value

    with pytest.raises(LLMConfigError) as excinfo:
        LLMConfig.from_recorded(source, environ=_env())

    assert excinfo.value.code == code


@pytest.mark.parametrize("budget", ["0", "-1", "nan"])
def test_invalid_recorded_budget_is_rejected(budget: str) -> None:
    source = _source(cost_budget_usd=None)
    source["parameters"]["cost_budget_usd"] = budget

    with pytest.raises(LLMConfigError) as excinfo:
        LLMConfig.from_recorded(source, environ=_env())

    assert excinfo.value.code == "llm_config_invalid_budget"


def test_missing_budget_is_rejected() -> None:
    source = _source(cost_budget_usd=None)
    source["parameters"].pop("cost_budget_usd")

    with pytest.raises(LLMConfigError) as excinfo:
        LLMConfig.from_recorded(source, environ=_env())

    assert excinfo.value.code == "llm_config_invalid_budget"


def test_missing_api_key_is_reported_as_not_configured() -> None:
    env = _env()
    env.pop("ANTHROPIC_API_KEY")

    with pytest.raises(LLMConfigError) as excinfo:
        LLMConfig.from_recorded(_source(), environ=env)

    assert excinfo.value.code == "llm_config_missing_key"
