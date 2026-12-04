"""Unit tests for the canonical fault compiler and support matrix."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from services.faults.compiler import (
    FAULT_CAPABILITIES,
    SCHEMA_FAULT_TYPES,
    SUPPORTED_PRODUCT_FAULTS,
    FaultCompileError,
    compile_fault_plan,
)

ROOT = Path(__file__).resolve().parents[2]


def _capability_fault(capability: Any, index: int) -> dict[str, Any]:
    triggers = sorted(capability.allowed_triggers)
    return {
        "id": f"FC-COMPILER-{index}",
        "layer": capability.required_layer or "test_driver",
        "type": capability.fault_type,
        "trigger": triggers[0] if triggers else "server.downstream.accepted",
    }


def test_capability_matrix_matches_schema_vocabulary() -> None:
    schema = json.loads((ROOT / "docs/04_api/fault-plan.schema.json").read_text())
    schema_types = set(schema["$defs"]["fault"]["properties"]["type"]["enum"])

    assert schema_types == SCHEMA_FAULT_TYPES
    assert schema_types == set(FAULT_CAPABILITIES)


def test_executable_subset_matches_product_fault_types() -> None:
    executable = {
        fault_type
        for fault_type, capability in FAULT_CAPABILITIES.items()
        if capability.executable
    }

    assert executable == set(SUPPORTED_PRODUCT_FAULTS)


@pytest.mark.parametrize(
    "fault_type",
    sorted(
        fault_type
        for fault_type, capability in FAULT_CAPABILITIES.items()
        if capability.executable
    ),
)
def test_each_executable_fault_compiles_alone(fault_type: str) -> None:
    capability = FAULT_CAPABILITIES[fault_type]
    plan = [_capability_fault(capability, 1)]

    product = compile_fault_plan(plan, mode="product")
    dry_run = compile_fault_plan(plan, mode="dry_run")

    assert product.executable is True
    assert dry_run.executable is True
    assert product.items[0].route == capability.route
    assert product.items[0].injection_layer_enum in {
        "CLIENT",
        "CLIENT_SDK",
        "PROXY",
        "REFERENCE_SERVER",
        "PAYMENT_SIMULATOR",
        "BUSINESS_BACKEND",
        "READ_MODEL",
        "AGENT",
        "TEST_DRIVER",
    }


@pytest.mark.parametrize(
    "fault_type",
    sorted(
        fault_type
        for fault_type, capability in FAULT_CAPABILITIES.items()
        if not capability.executable
    ),
)
def test_schema_only_faults_are_rejected_in_product_mode(fault_type: str) -> None:
    capability = FAULT_CAPABILITIES[fault_type]
    plan = [_capability_fault(capability, 1)]

    with pytest.raises(FaultCompileError) as excinfo:
        compile_fault_plan(plan, mode="product")
    assert fault_type in str(excinfo.value)

    preview = compile_fault_plan(plan, mode="dry_run")
    assert preview.executable is False
    assert any(fault_type in reason for reason in preview.reasons)


def test_proxy_fault_requires_proxy_layer() -> None:
    plan = [
        {
            "id": "FC-WRONG-LAYER",
            "layer": "agent",
            "type": "drop_before_forward",
            "trigger": "proxy.request.received",
        }
    ]

    with pytest.raises(FaultCompileError) as excinfo:
        compile_fault_plan(plan, mode="product")
    assert "layer=proxy" in str(excinfo.value)


def test_detach_requires_payment_simulator_layer() -> None:
    plan = [
        {
            "id": "FC-WRONG-DETACH",
            "layer": "proxy",
            "type": "detach_and_delay_commit",
            "trigger": "server.downstream.accepted",
        }
    ]

    with pytest.raises(FaultCompileError) as excinfo:
        compile_fault_plan(plan, mode="product")
    assert "payment_simulator" in str(excinfo.value)


def test_trigger_outside_allowlist_is_rejected_but_previewed_honestly() -> None:
    plan = [
        {
            "id": "FC-BAD-TRIGGER",
            "layer": "proxy",
            "type": "drop_before_forward",
            "trigger": "provider.effect.committed",
        }
    ]

    with pytest.raises(FaultCompileError):
        compile_fault_plan(plan, mode="product")

    preview = compile_fault_plan(plan, mode="dry_run")
    assert preview.executable is False
    assert any("trigger" in reason for reason in preview.reasons)


def test_max_fires_other_than_one_is_not_executable() -> None:
    plan = [
        {
            "id": "FC-TWICE",
            "layer": "proxy",
            "type": "drop_before_forward",
            "trigger": "proxy.request.received",
            "max_fires": 2,
        }
    ]

    with pytest.raises(FaultCompileError) as excinfo:
        compile_fault_plan(plan, mode="product")
    assert "max_fires=1" in str(excinfo.value)

    preview = compile_fault_plan(plan, mode="dry_run")
    assert preview.executable is False
    assert preview.items[0].max_fires == 2


def test_proxy_and_worker_faults_cannot_be_combined() -> None:
    plan = [
        {
            "id": "FC-MIX-DROP",
            "layer": "proxy",
            "type": "drop_before_forward",
            "trigger": "proxy.request.received",
        },
        {
            "id": "FC-MIX-DETACH",
            "layer": "payment_simulator",
            "type": "detach_and_delay_commit",
            "trigger": "server.downstream.accepted",
        },
    ]

    with pytest.raises(FaultCompileError) as excinfo:
        compile_fault_plan(plan, mode="product")
    assert "cannot be combined" in str(excinfo.value)

    preview = compile_fault_plan(plan, mode="dry_run")
    assert preview.executable is False
    assert any("cannot be combined" in reason for reason in preview.reasons)


def test_attempt_plan_is_derived_from_fault_types() -> None:
    duplicate = compile_fault_plan(
        [
            {
                "id": "SC-F-004",
                "layer": "test_driver",
                "type": "duplicate_delivery",
                "trigger": "server.downstream.accepted",
            }
        ]
    )
    assert duplicate.attempt_plan == {
        "attempts": 2,
        "attempt_origin": "PROXY_FAULT",
        "same_idempotency_key": True,
        "parent_attempt_links": True,
        "concurrent": False,
        "crash_after_backend_success": False,
    }

    new_key = compile_fault_plan(
        [
            {
                "id": "SC-F-007",
                "layer": "agent",
                "type": "retry_with_new_idempotency_key",
                "trigger": "agent.retry.decision",
            }
        ]
    )
    assert new_key.attempt_plan["attempts"] == 2
    assert new_key.attempt_plan["same_idempotency_key"] is False


def test_crash_fault_keeps_single_attempt() -> None:
    compiled = compile_fault_plan(
        [
            {
                "id": "SC-F-009",
                "layer": "reference_server",
                "type": "crash_after_backend_success_before_response_record",
                "trigger": "server.downstream.accepted",
            }
        ]
    )

    assert compiled.attempt_plan["attempts"] == 1
    assert compiled.attempt_plan["crash_after_backend_success"] is True


def test_duplicate_fault_ids_are_structural_errors() -> None:
    fault = {
        "id": "FC-DUP",
        "layer": "proxy",
        "type": "drop_before_forward",
        "trigger": "proxy.request.received",
    }

    with pytest.raises(FaultCompileError) as excinfo:
        compile_fault_plan([fault, dict(fault)], mode="dry_run")
    assert "duplicate fault id" in str(excinfo.value)


def test_invalid_attempt_targets_are_structural_errors() -> None:
    fault = {
        "id": "FC-BAD-ATTEMPT",
        "layer": "proxy",
        "type": "drop_before_forward",
        "trigger": "proxy.request.received",
        "params": {"attempt_no": "1"},
    }

    with pytest.raises(FaultCompileError) as excinfo:
        compile_fault_plan([fault], mode="dry_run")
    assert "attempt_no" in str(excinfo.value)

    fault["params"] = {"attempt_no": 1, "attempt_numbers": [1]}
    with pytest.raises(FaultCompileError) as excinfo:
        compile_fault_plan([fault], mode="dry_run")
    assert "both" in str(excinfo.value)


def test_replay_rejects_proxy_faults_with_a_specific_reason() -> None:
    plan = [
        {
            "id": "FC-REPLAY-DROP",
            "layer": "proxy",
            "type": "drop_before_forward",
            "trigger": "proxy.request.received",
        }
    ]

    with pytest.raises(FaultCompileError) as excinfo:
        compile_fault_plan(plan, mode="replay")
    assert "replay of proxy-layer faults" in str(excinfo.value)


def test_dry_run_returns_scheduler_shape_for_mixed_plan() -> None:
    plan = [
        {
            "id": "FC-DRY-DROP",
            "layer": "proxy",
            "type": "drop_before_forward",
            "trigger": "proxy.request.received",
        },
        {
            "id": "FC-DRY-LATE",
            "layer": "payment_simulator",
            "type": "detach_and_delay_commit",
            "trigger": "server.downstream.accepted",
            "delay_ms": 250,
        },
    ]

    preview = compile_fault_plan(plan, mode="dry_run")
    scheduler_items = preview.scheduler_items()

    assert preview.executable is False
    assert [item["id"] for item in scheduler_items] == ["FC-DRY-DROP", "FC-DRY-LATE"]
    assert scheduler_items[1]["delay_ms"] == 250
    assert {row["route"] for row in preview.support_rows()} == {"proxy", "worker"}
