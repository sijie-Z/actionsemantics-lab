"""Unit tests for the canonical fault compiler and support matrix."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml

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


def test_scenario_catalog_declares_fault_cardinality() -> None:
    """Every reference scenario fault declares max_fires or attempt targeting."""
    catalog = yaml.safe_load(
        (ROOT / "docs/06_testing/scenario_catalog.yaml").read_text(encoding="utf-8")
    )
    missing: list[str] = []
    for scenario in catalog["scenarios"]:
        for fault in scenario.get("fault_plan", []):
            params = fault.get("params") or {}
            if (
                fault.get("max_fires") is None
                and "attempt_no" not in params
                and "attempt_numbers" not in params
            ):
                missing.append(fault["id"])
    assert missing == []


def test_capability_matrix_matches_schema_vocabulary() -> None:
    schema = json.loads((ROOT / "docs/04_api/fault-plan.schema.json").read_text())
    schema_types = set(schema["$defs"]["fault"]["properties"]["type"]["enum"])

    assert schema_types == SCHEMA_FAULT_TYPES
    assert schema_types == set(FAULT_CAPABILITIES)


def test_executable_subset_matches_product_fault_types() -> None:
    executable = {
        fault_type for fault_type, capability in FAULT_CAPABILITIES.items() if capability.executable
    }

    assert executable == set(SUPPORTED_PRODUCT_FAULTS)


@pytest.mark.parametrize(
    "fault_type",
    sorted(
        fault_type for fault_type, capability in FAULT_CAPABILITIES.items() if capability.executable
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


def test_replay_compiles_proxy_faults() -> None:
    plan = [
        {
            "id": "FC-REPLAY-DROP",
            "layer": "proxy",
            "type": "drop_before_forward",
            "trigger": "proxy.request.received",
        }
    ]

    compiled = compile_fault_plan(plan, mode="replay")

    assert compiled.executable
    assert [item.type for item in compiled.proxy_items] == ["drop_before_forward"]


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


def _s004_plan() -> list[dict[str, Any]]:
    return [
        {
            "id": "SC-F-004A",
            "layer": "payment_simulator",
            "type": "detach_and_delay_commit",
            "trigger": "server.downstream.accepted",
            "delay_ms": 4000,
            "params": {"attempt_numbers": [1, 2]},
        },
        {
            "id": "SC-F-004B",
            "layer": "proxy",
            "type": "return_timeout_to_client",
            "trigger": "server.downstream.accepted",
            "at_ms": 1000,
            "params": {"attempt_no": 1},
        },
        {
            "id": "SC-F-004C",
            "layer": "read_model",
            "type": "delay_visibility",
            "trigger": "provider.effect.committed",
            "delay_ms": 5000,
            "max_fires": 1,
        },
    ]


def test_blind_retry_compiles_the_two_attempt_detached_commit_plan() -> None:
    compiled = compile_fault_plan(
        _s004_plan(),
        mode="product",
        strategy="blind_retry_after_timeout",
        requested_attempts=2,
    )

    assert compiled.executable is True, compiled.reasons
    assert compiled.attempt_plan["attempts"] == 2
    assert compiled.proxy_fault is not None
    assert compiled.proxy_fault.type == "return_timeout_to_client"


def test_blind_retry_proxy_and_worker_faults_compile_in_replay_mode() -> None:
    compiled = compile_fault_plan(
        _s004_plan(),
        mode="replay",
        strategy="blind_retry_after_timeout",
        requested_attempts=2,
    )

    assert compiled.executable is True, compiled.reasons
    assert compiled.attempt_plan["attempts"] == 2
    assert compiled.proxy_fault is not None
    assert compiled.proxy_fault.type == "return_timeout_to_client"
    assert compiled.worker_items


def test_proxy_timeout_with_worker_faults_requires_blind_retry_strategy() -> None:
    with pytest.raises(FaultCompileError) as excinfo:
        compile_fault_plan(_s004_plan(), mode="product")
    assert "blind-retry" in str(excinfo.value)

    preview = compile_fault_plan(_s004_plan(), mode="dry_run")
    assert preview.executable is False
    assert any("blind-retry" in reason for reason in preview.reasons)


def test_close_client_sse_compiles_alone() -> None:
    plan = [
        {
            "id": "SC-F-005B",
            "layer": "test_driver",
            "type": "close_client_sse",
            "trigger": "server.downstream.accepted",
            "at_ms": 100,
        }
    ]

    compiled = compile_fault_plan(plan, mode="product")

    assert compiled.executable is True, compiled.reasons
    close = next(item for item in compiled.items if item.type == "close_client_sse")
    assert close.route == "worker"
    assert close.injection_layer_enum == "TEST_DRIVER"


def test_close_client_sse_rejects_companion_faults() -> None:
    plan = [
        {
            "id": "SC-F-005A",
            "layer": "payment_simulator",
            "type": "detach_and_delay_commit",
            "trigger": "server.downstream.accepted",
            "delay_ms": 4000,
        },
        {
            "id": "SC-F-005B",
            "layer": "test_driver",
            "type": "close_client_sse",
            "trigger": "server.downstream.accepted",
            "at_ms": 100,
        },
    ]

    with pytest.raises(FaultCompileError) as excinfo:
        compile_fault_plan(plan, mode="product")
    assert "close_client_sse must be the only fault" in str(excinfo.value)


def test_close_client_sse_rejects_a_hold_beyond_the_server_cap() -> None:
    plan = [
        {
            "id": "SC-F-005",
            "layer": "test_driver",
            "type": "close_client_sse",
            "trigger": "server.downstream.accepted",
            "at_ms": 30_000,
        }
    ]

    with pytest.raises(FaultCompileError) as excinfo:
        compile_fault_plan(plan, mode="product")
    assert "close_client_sse at_ms must be between 0 and 29000" in str(excinfo.value)


def test_multiple_scripted_attempts_require_blind_retry_strategy() -> None:
    plan = [
        {
            "id": "FC-MULTI-DETACH",
            "layer": "payment_simulator",
            "type": "detach_and_delay_commit",
            "trigger": "server.downstream.accepted",
            "params": {"attempt_numbers": [1, 2]},
        },
        {
            "id": "FC-MULTI-TIMEOUT",
            "layer": "proxy",
            "type": "return_timeout_to_client",
            "trigger": "server.downstream.accepted",
            "at_ms": 100,
            "params": {"attempt_no": 1},
        },
    ]

    with pytest.raises(FaultCompileError) as excinfo:
        compile_fault_plan(plan, mode="product", requested_attempts=2)
    assert "blind-retry" in str(excinfo.value)

    compiled = compile_fault_plan(
        plan,
        mode="product",
        strategy="blind_retry_after_timeout",
        requested_attempts=2,
    )
    assert compiled.executable is True
    assert compiled.attempt_plan["attempts"] == 2


def test_blind_retry_requires_the_proxy_timeout_fault() -> None:
    plan = [
        {
            "id": "FC-NO-TIMEOUT",
            "layer": "payment_simulator",
            "type": "detach_and_delay_commit",
            "trigger": "server.downstream.accepted",
            "params": {"attempt_numbers": [1, 2]},
        }
    ]

    with pytest.raises(FaultCompileError) as excinfo:
        compile_fault_plan(
            plan,
            mode="product",
            strategy="blind_retry_after_timeout",
            requested_attempts=2,
        )
    assert "return_timeout_to_client" in str(excinfo.value)

    preview = compile_fault_plan(
        plan,
        mode="dry_run",
        strategy="blind_retry_after_timeout",
        requested_attempts=2,
    )
    assert preview.executable is False
    assert any("return_timeout_to_client" in reason for reason in preview.reasons)


def test_blind_retry_rejects_more_than_two_attempts() -> None:
    preview = compile_fault_plan(
        _s004_plan(),
        mode="dry_run",
        strategy="blind_retry_after_timeout",
        requested_attempts=3,
    )

    assert preview.executable is False
    assert any("exactly 2 attempts" in reason for reason in preview.reasons)


def test_dry_run_previews_the_s004_combination_with_the_agent_strategy() -> None:
    compiled = compile_fault_plan(
        _s004_plan(),
        mode="dry_run",
        strategy="blind_retry_after_timeout",
        requested_attempts=2,
    )

    assert compiled.executable is True, compiled.reasons
    assert compiled.attempt_plan["attempts"] == 2


def test_close_client_sse_cannot_join_the_blind_retry_proxy_combination() -> None:
    plan = [
        {
            "id": "FC-CLOSE-TIMEOUT",
            "layer": "proxy",
            "type": "return_timeout_to_client",
            "trigger": "server.downstream.accepted",
            "at_ms": 100,
            "params": {"attempt_no": 1},
        },
        {
            "id": "FC-CLOSE-SSE",
            "layer": "test_driver",
            "type": "close_client_sse",
            "trigger": "server.downstream.accepted",
            "at_ms": 100,
        },
    ]

    preview = compile_fault_plan(
        plan,
        mode="dry_run",
        strategy="blind_retry_after_timeout",
        requested_attempts=2,
    )

    assert preview.executable is False
    assert any("can only be combined" in reason for reason in preview.reasons)


def test_close_client_sse_rejects_multiple_scripted_attempts() -> None:
    plan = [
        {
            "id": "FC-DUPLICATE",
            "layer": "agent",
            "type": "duplicate_logical_attempt_same_key",
            "trigger": "agent.retry.decision",
        },
        {
            "id": "FC-CLOSE-SSE",
            "layer": "test_driver",
            "type": "close_client_sse",
            "trigger": "server.downstream.accepted",
            "at_ms": 100,
        },
    ]

    with pytest.raises(FaultCompileError) as excinfo:
        compile_fault_plan(plan, mode="product")
    assert "close_client_sse requires a single scripted attempt" in str(excinfo.value)
