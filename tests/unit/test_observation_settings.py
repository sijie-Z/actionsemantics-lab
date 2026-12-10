"""Observation settings have one canonical form and one safe deadline verdict."""

from __future__ import annotations

import pytest

from services.faults.product_plan import (
    ProductFaultPlanError,
    normalize_observation,
    parse_observation,
)

pytestmark = pytest.mark.unit

BASE = {
    "oracle_checkpoints_ms": [500, 0, 500, 1000],
    "final_deadline_ms": 5000,
    "unknown_if_deadline_exceeded": True,
}


def test_normalize_sorts_and_deduplicates_checkpoints() -> None:
    normalized = normalize_observation(BASE)
    assert normalized == {
        "oracle_checkpoints_ms": [0, 500, 1000],
        "final_deadline_ms": 5000,
        "unknown_if_deadline_exceeded": True,
    }


def test_normalize_rejects_disabling_unknown_on_deadline() -> None:
    with pytest.raises(ProductFaultPlanError, match="must be true"):
        normalize_observation({**BASE, "unknown_if_deadline_exceeded": False})
    with pytest.raises(ProductFaultPlanError, match="must be true"):
        normalize_observation({**BASE, "unknown_if_deadline_exceeded": "yes"})


def test_normalize_rejects_invalid_checkpoints_and_deadline() -> None:
    for checkpoints in ([-1], [True], ["0"], "0"):
        with pytest.raises(ProductFaultPlanError):
            normalize_observation({**BASE, "oracle_checkpoints_ms": checkpoints})
    for deadline in (0, -1, True, "5000"):
        with pytest.raises(ProductFaultPlanError):
            normalize_observation({**BASE, "final_deadline_ms": deadline})
    with pytest.raises(ProductFaultPlanError):
        normalize_observation([])  # type: ignore[arg-type]


def test_parse_observation_uses_the_canonical_values() -> None:
    window = parse_observation(BASE)
    assert window.enabled is True
    assert window.checkpoints_ms == (0, 500, 1000)
    assert window.final_deadline_ms == 5000
    assert window.unknown_if_deadline_exceeded is True
    assert parse_observation(None).enabled is False


def test_defaults_are_canonical_and_keep_unknown() -> None:
    assert normalize_observation({}) == {
        "oracle_checkpoints_ms": [],
        "final_deadline_ms": 15000,
        "unknown_if_deadline_exceeded": True,
    }
