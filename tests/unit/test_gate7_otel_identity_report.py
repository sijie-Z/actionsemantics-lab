"""FR-054 report evidence: trace/span never participate in report identity.

The report derives ``attempt_count`` from distinct ``attempt_id`` values and
``correlation_summary`` from ``link_method``. It does not group, deduplicate,
or select events by ``trace_id``/``span_id``. This unit test feeds a trace
collision and a cross-trace retry to the real report builder and asserts the
metrics that would change if trace were treated as identity.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest

from packages.contracts.loader import load_raw
from services.api.reporting import build_report

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
GATE1_CONTRACT = ROOT / "tests/fixtures/refund_gate1.contract.yaml"
SHARED_TRACE = "4bf92f3577b34da6a3ce929d0e0e4736"
SHARED_SPAN = "00f067aa0ba902b7"
OTHER_TRACE = "0af7651916cd43dd8448eb211c80319c"


def _event(
    sequence_no: int,
    *,
    logical_action_id: str,
    attempt_id: str,
    trace_id: str,
    span_id: str,
    link_method: str = "EXPLICIT",
    confidence: str = "HIGH",
    event_type: str = "agent.action.created",
) -> dict[str, Any]:
    return {
        "event_id": f"00000000-0000-4000-8000-{sequence_no:012d}",
        "run_id": "00000000-0000-4000-8000-000000000000",
        "sequence_no": sequence_no,
        "event_type": event_type,
        "source_component": "agent",
        "attempt_origin": "AGENT",
        "logical_action_id": logical_action_id,
        "attempt_id": attempt_id,
        "trace_id": trace_id,
        "span_id": span_id,
        "link_method": link_method,
        "confidence": confidence,
        "redacted": True,
        "attributes": {},
    }


class _StubRepository:
    """Minimal read-only repository surface consumed by build_report()."""

    def __init__(self, events: list[dict[str, Any]]) -> None:
        self.events = events

    def get_run(self, run_id: str) -> dict[str, Any]:
        return {
            "run_id": run_id,
            "state": "COMPLETED",
            "result": "PASS",
            "protocol_profile": "mcp-http-2026-07-28",
            "seed": 7102026,
            "started_at": datetime(2026, 12, 4, tzinfo=UTC),
            "finished_at": datetime(2026, 12, 4, 0, 0, 1, tzinfo=UTC),
            "scenario_id": "scenario-row-1",
        }

    def get_scenario(self, scenario_id: str) -> dict[str, Any]:
        return {"content_hash": "sha256:scenario", "contract_id": "contract-row-1"}

    def get_contract(self, contract_id: str) -> dict[str, Any]:
        return {
            "contract": load_raw(GATE1_CONTRACT),
            "contract_row": {"content_hash": "sha256:contract"},
        }

    def list_events(self, run_id: str) -> list[dict[str, Any]]:
        return self.events

    def list_all_events(self, run_id: str) -> list[dict[str, Any]]:
        return self.events

    def list_fault_executions(self, run_id: str) -> list[dict[str, Any]]:
        return []

    def list_snapshots(self, run_id: str) -> list[dict[str, Any]]:
        return [
            {
                "id": "snapshot-baseline",
                "checkpoint": "baseline",
                "observed_at": "2026-12-04T00:00:00+00:00",
                "snapshot_json": {
                    "outcome": "NOT_DISPATCHED",
                    "confidence": "HIGH",
                    "effect_count": 0,
                    "total_amount_minor": 0,
                    "currency": "USD",
                    "evidence_source": "provider.refund_effects",
                    "link_method": "CONTRACT",
                },
            },
            {
                "id": "snapshot-final",
                "checkpoint": "final",
                "observed_at": "2026-12-04T00:00:01+00:00",
                "snapshot_json": {
                    "outcome": "COMMITTED",
                    "confidence": "HIGH",
                    "effect_count": 1,
                    "total_amount_minor": 5000,
                    "currency": "USD",
                    "effects": [{"provider_payment_id": "PAY-G1-001"}],
                    "evidence_source": "provider.refund_effects",
                    "link_method": "EXPLICIT",
                },
            },
        ]


def test_report_attempt_count_uses_attempt_ids_not_trace_ids() -> None:
    events = [
        # Two logical actions share one observation trace.
        _event(
            1,
            logical_action_id="la-otel-a",
            attempt_id="11111111-1111-4111-8111-111111111111",
            trace_id=SHARED_TRACE,
            span_id=SHARED_SPAN,
        ),
        _event(
            2,
            logical_action_id="la-otel-b",
            attempt_id="22222222-2222-4222-8222-222222222222",
            trace_id=SHARED_TRACE,
            span_id=SHARED_SPAN,
        ),
        # A retry of the first logical action lands on a different trace.
        _event(
            3,
            logical_action_id="la-otel-a",
            attempt_id="33333333-3333-4333-8333-333333333333",
            trace_id=OTHER_TRACE,
            span_id="c4a1d2e3f4051627",
            link_method="CONTRACT",
            event_type="agent.retry.decision",
        ),
    ]
    repo = _StubRepository(events)

    report = build_report(cast(Any, repo), "00000000-0000-4000-8000-000000000000")

    # If trace were identity this would be 1 (shared trace) or 2 (logical
    # actions). Distinct attempt IDs are the only correct count, and the
    # cross-trace retry must not create or split an action.
    assert report["metrics"]["attempt_count"] == 3
    assert len({event["attempt_id"] for event in events}) == 3
    assert len({event["trace_id"] for event in events}) == 2
    assert report["correlation_summary"] == {
        "linked_events": 3,
        "heuristic_links": 0,
        "unknown_links": 0,
    }
    # The verdict comes from the Oracle snapshot contract; trace/span are not
    # report identity and are never emitted as verdict fields. The report-level
    # label is the weakest contributing edge: the baseline is CONTRACT/HIGH and
    # the final snapshot is EXPLICIT/HIGH, so the aggregate is CONTRACT/HIGH.
    assert report["result"] == "PASS"
    assert report["oracle_verdict"]["link_method"] == "CONTRACT"
    assert report["metrics"]["effect_count"] == 1
    assert "trace_id" not in report
    assert "span_id" not in report
