"""API request-model bounds that protect BIGINT storage."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from pydantic import ValidationError

from services.api.app import ScenarioCreate

pytestmark = pytest.mark.unit


def _scenario(**overrides: Any) -> ScenarioCreate:
    payload: dict[str, Any] = {
        "project_id": uuid.uuid4(),
        "name": "validation-scenario",
        "target_id": uuid.uuid4(),
        "contract_id": uuid.uuid4(),
        "protocol_profile": "mcp-http-2026-07-28",
        "seed": 0,
        "initial_state": {
            "refund_case_id": "CASE-1",
            "order_id": "ORDER-1",
            "provider_payment_id": "PAY-1",
            "amount_minor": 100,
            "currency": "USD",
            "order_total_minor": 100,
            "captured_amount_minor": 100,
        },
        "fault_plan": [],
        "observation": {},
        "agent_profile": {},
    }
    payload.update(overrides)
    return ScenarioCreate(**payload)


def test_scenario_seed_accepts_the_jcs_safe_integer_maximum() -> None:
    scenario = _scenario(seed=2**53 - 1)

    assert scenario.seed == 2**53 - 1


def test_scenario_seed_rejects_values_above_the_jcs_safe_integer_range() -> None:
    with pytest.raises(ValidationError):
        _scenario(seed=2**53)
