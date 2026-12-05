"""Unit tests for strategy-aware worker argument and status helpers."""

from __future__ import annotations

import pytest

from services.faults.product_plan import parse_fault_plan
from services.worker.runner import (
    DETACHED_COMMIT_DELAY_MS,
    _apply_faults_to_arguments,
    _cancel_evidence_valid,
    _normalize_status,
    _status_config,
)

pytestmark = pytest.mark.unit


def test_eventual_summary_not_visible_is_retry_worthy() -> None:
    observation = _normalize_status(
        "get_refund_summary",
        {"visible_status": "NOT_VISIBLE", "visible_effect_count": 0},
    )

    assert observation["not_found"] is True
    assert observation["visible"] is False
    assert observation["authoritative"] is False


def test_authoritative_status_without_rows_is_not_retry_worthy() -> None:
    observation = _normalize_status(
        "get_refund_status",
        {
            "aggregate": "UNKNOWN",
            "operations": [],
            "authoritative_for_accepted_jobs": True,
        },
    )

    assert observation["not_found"] is False
    assert observation["visible"] is False


def test_authoritative_status_in_flight_is_not_visible() -> None:
    observation = _normalize_status(
        "get_refund_status",
        {
            "aggregate": "IN_FLIGHT",
            "operations": [{"state": "ACCEPTED"}],
            "authoritative_for_accepted_jobs": True,
        },
    )

    assert observation["not_found"] is False
    assert observation["visible"] is False


def test_status_config_rejects_invalid_values_with_safe_defaults() -> None:
    config = _status_config(
        {
            "retry_key_mode": "bogus",
            "status_tool": "not-a-tool",
            "status_query_after_timeout_ms": -1,
            "retry_after_status_not_found_ms": 99_999,
        }
    )

    assert config["retry_key_mode"] == "stable"
    assert config["status_tool"] == "get_refund_summary"
    assert config["status_query_after_timeout_ms"] == 1000
    assert config["retry_after_status_not_found_ms"] == 30_000


def test_provider_detached_profile_sets_a_fixture_commit_window() -> None:
    faults = parse_fault_plan([]).for_attempt(1)

    arguments = _apply_faults_to_arguments(
        {"amount_minor": 5000},
        faults,
        provider_profile={"commit_mode": "detached_durable_job"},
    )

    assert arguments["commit_mode"] == "detached"
    assert arguments["commit_delay_ms"] == DETACHED_COMMIT_DELAY_MS


def test_detach_fault_delay_overrides_the_provider_profile_default() -> None:
    faults = parse_fault_plan(
        [
            {
                "id": "CF-DETACH",
                "layer": "payment_simulator",
                "type": "detach_and_delay_commit",
                "trigger": "server.downstream.accepted",
                "delay_ms": 7000,
            }
        ]
    ).for_attempt(1)

    arguments = _apply_faults_to_arguments(
        {"amount_minor": 5000},
        faults,
        provider_profile={"commit_mode": "detached_durable_job"},
    )

    assert arguments["commit_mode"] == "detached"
    assert arguments["commit_delay_ms"] == 7000


def test_close_fault_sets_the_hold_for_its_trigger() -> None:
    accepted = parse_fault_plan(
        [
            {
                "id": "CF-CLOSE-A",
                "layer": "test_driver",
                "type": "close_client_sse",
                "trigger": "server.downstream.accepted",
                "at_ms": 100,
            }
        ]
    ).for_attempt(1)
    accepted_args = _apply_faults_to_arguments({"amount_minor": 5000}, accepted)
    assert accepted_args["hold_after_accepted_ms"] >= 2000
    assert "hold_after_commit_ms" not in accepted_args

    committed = parse_fault_plan(
        [
            {
                "id": "CF-CLOSE-C",
                "layer": "test_driver",
                "type": "close_client_sse",
                "trigger": "provider.effect.committed",
            }
        ]
    ).for_attempt(1)
    committed_args = _apply_faults_to_arguments({"amount_minor": 5000}, committed)
    assert committed_args["hold_after_commit_ms"] >= 2000
    assert "hold_after_accepted_ms" not in committed_args


def test_cancel_evidence_requires_a_provider_outcome() -> None:
    assert (
        _cancel_evidence_valid(
            "server.downstream.accepted",
            {
                "provider_cancel_status": "CANCELLED_BEFORE_COMMIT",
                "post_commit": False,
            },
        )
        is True
    )
    assert (
        _cancel_evidence_valid(
            "server.downstream.accepted",
            {"provider_cancel_status": None, "post_commit": None},
        )
        is False
    )
    assert (
        _cancel_evidence_valid(
            "server.downstream.accepted",
            {"provider_cancel_status": "CANCELLED_BEFORE_COMMIT", "post_commit": None},
        )
        is False
    )


def test_committed_trigger_cancel_evidence_must_confirm_the_commit() -> None:
    assert (
        _cancel_evidence_valid(
            "provider.effect.committed",
            {"provider_cancel_status": "JOB_ALREADY_COMMITTED", "post_commit": True},
        )
        is True
    )
    assert (
        _cancel_evidence_valid(
            "provider.effect.committed",
            {"provider_cancel_status": "JOB_ALREADY_COMMITTED", "post_commit": False},
        )
        is False
    )
