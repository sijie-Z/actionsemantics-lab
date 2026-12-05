"""LLM replay must fail closed when the source configuration cannot be restored."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest

from services.agent.llm import (
    MODEL_PROVIDER,
    PROMPT_VERSION,
    TOOL_SCHEMA_SHA256,
    LLMConfig,
)
from services.api.app import _verify_llm_restore

pytestmark = pytest.mark.unit


def _config() -> LLMConfig:
    return LLMConfig(
        api_key="test-key",
        model="model-a",
        cost_budget_usd=Decimal(5),
        base_url="https://api.anthropic.com",
        timeout_seconds=30.0,
        max_tokens=1024,
        input_usd_per_mtok=Decimal(1),
        output_usd_per_mtok=Decimal(2),
    )


def _source(**overrides: Any) -> dict[str, Any]:
    source: dict[str, Any] = {
        "provider": MODEL_PROVIDER,
        "model": "model-a",
        "base_url": "https://api.anthropic.com",
        "prompt_version": PROMPT_VERSION,
        "tool_schema_sha256": TOOL_SCHEMA_SHA256,
        "cost_budget_usd": "9",
        "parameters": {
            "max_tokens": 1024,
            "timeout_seconds": 30.0,
            "input_usd_per_mtok": "1",
            "output_usd_per_mtok": "2",
            "cost_budget_usd": "9",
        },
    }
    source.update(overrides)
    return source


def test_matching_source_configuration_is_accepted() -> None:
    _verify_llm_restore(_source(), _config())


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("provider", "another-provider"),
        ("model", "model-b"),
        ("base_url", "https://example.test"),
        ("base_url", None),
        ("prompt_version", "prompt-0"),
        ("tool_schema_sha256", "0" * 64),
        ("parameters", None),
    ],
)
def test_source_identity_drift_is_rejected(field: str, value: Any) -> None:
    with pytest.raises((TypeError, ValueError)):
        _verify_llm_restore(_source(**{field: value}), _config())


@pytest.mark.parametrize(
    ("parameter", "value"),
    [
        ("max_tokens", 2048),
        ("timeout_seconds", 60.0),
        ("input_usd_per_mtok", "3"),
        ("output_usd_per_mtok", "4"),
    ],
)
def test_behavior_affecting_parameter_drift_is_rejected(parameter: str, value: Any) -> None:
    source = _source()
    source["parameters"][parameter] = value

    with pytest.raises(ValueError, match="changed"):
        _verify_llm_restore(source, _config())
