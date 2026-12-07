"""Gate 4: report-level link/confidence aggregates the weakest contributing edge.

Contributing edges are the final Oracle snapshot, an authoritative baseline
snapshot (a pre-dispatch UNKNOWN baseline is not used for delta or verdict),
and effect events that carry an ``effect_id``. Diagnostic events, agent claims,
fault markers and trace/span metadata never participate.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest

from packages.contracts.loader import load_raw
from services.api.reporting import build_report
from services.api.repository import Repository

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
GATE1_CONTRACT = ROOT / "tests/fixtures/refund_gate1.contract.yaml"
EFFECT_ID = "44444444-4444-4444-8444-444444444444"


def _snapshot_row(
    checkpoint: str,
    *,
    outcome: str,
    confidence: str,
    link_method: str,
    effect_count: int,
    total_amount_minor: int,
) -> dict[str, Any]:
    return {
        "id": f"snapshot-{checkpoint}",
        "checkpoint": checkpoint,
        "observed_at": "2026-12-07T00:00:00+00:00",
        "snapshot_json": {
            "outcome": outcome,
            "confidence": confidence,
            "effect_count": effect_count,
            "total_amount_minor": total_amount_minor,
            "currency": "USD",
            "effects": (
                [{"provider_payment_id": "PAY-G1-001", "effect_id": EFFECT_ID}]
                if effect_count
                else []
            ),
            "evidence_source": "provider.refund_effects",
            "link_method": link_method,
        },
    }


def _event(
    sequence_no: int,
    *,
    event_type: str,
    link_method: str,
    confidence: str,
    effect_id: str | None = None,
    attributes: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "event_id": f"00000000-0000-4000-8000-{sequence_no:012d}",
        "run_id": "00000000-0000-4000-8000-000000000000",
        "sequence_no": sequence_no,
        "event_type": event_type,
        "source_component": "test_driver",
        "attempt_origin": "AGENT",
        "attempt_id": "11111111-1111-4111-8111-111111111111",
        "effect_id": effect_id,
        "link_method": link_method,
        "confidence": confidence,
        "redacted": True,
        "attributes": attributes or {},
    }


class _StubRepository:
    def __init__(self, snapshots: list[dict[str, Any]], events: list[dict[str, Any]]) -> None:
        self.snapshots = snapshots
        self.events = events

    def get_run(self, run_id: str) -> dict[str, Any]:
        return {
            "run_id": run_id,
            "state": "COMPLETED",
            "result": "PASS",
            "protocol_profile": "mcp-http-2026-07-28",
            "seed": 7102026,
            "started_at": datetime(2026, 12, 7, tzinfo=UTC),
            "finished_at": datetime(2026, 12, 7, 0, 0, 1, tzinfo=UTC),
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
        raise AssertionError("build_report must read the complete event history")

    def list_all_events(self, run_id: str) -> list[dict[str, Any]]:
        return self.events

    def list_fault_executions(self, run_id: str) -> list[dict[str, Any]]:
        return []

    def list_snapshots(self, run_id: str) -> list[dict[str, Any]]:
        return self.snapshots


def _report(snapshots: list[dict[str, Any]], events: list[dict[str, Any]]) -> dict[str, Any]:
    repo = _StubRepository(snapshots, events)
    return build_report(cast(Any, repo), "00000000-0000-4000-8000-000000000000")


def test_repository_reads_every_event_page(monkeypatch: pytest.MonkeyPatch) -> None:
    repo = Repository("postgresql://unused")
    rows = [{"sequence_no": number} for number in range(1, 6)]
    calls: list[tuple[int, int]] = []

    def fake_list_events(
        run_id: str,
        after_sequence: int = 0,
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        calls.append((after_sequence, limit))
        remaining = [row for row in rows if row["sequence_no"] > after_sequence]
        return remaining[:limit]

    monkeypatch.setattr(repo, "list_events", fake_list_events)

    events = repo.list_all_events("run", page_size=2)

    assert [event["sequence_no"] for event in events] == [1, 2, 3, 4, 5]
    assert calls == [(0, 2), (2, 2), (4, 2)]


def test_weakest_snapshot_edge_matches_state_model_example() -> None:
    snapshots = [
        _snapshot_row(
            "baseline",
            outcome="NOT_DISPATCHED",
            confidence="HIGH",
            link_method="EXPLICIT",
            effect_count=0,
            total_amount_minor=0,
        ),
        _snapshot_row(
            "final",
            outcome="COMMITTED",
            confidence="HIGH",
            link_method="CONTRACT",
            effect_count=1,
            total_amount_minor=5000,
        ),
    ]

    report = _report(snapshots, [])

    assert report["result"] == "PASS"
    assert report["oracle_verdict"]["link_method"] == "CONTRACT"
    assert report["oracle_verdict"]["confidence"] == "HIGH"
    assert report["oracle_verdict"]["delta_effect_count"] == 1
    assert report["violations"] == []


def test_weakest_confidence_edge_is_separate_from_link_method() -> None:
    snapshots = [
        _snapshot_row(
            "baseline",
            outcome="NOT_DISPATCHED",
            confidence="MEDIUM",
            link_method="EXPLICIT",
            effect_count=0,
            total_amount_minor=0,
        ),
        _snapshot_row(
            "final",
            outcome="COMMITTED",
            confidence="HIGH",
            link_method="CONTRACT",
            effect_count=1,
            total_amount_minor=5000,
        ),
    ]

    report = _report(snapshots, [])

    assert report["result"] == "PASS"
    assert report["oracle_verdict"]["link_method"] == "CONTRACT"
    assert report["oracle_verdict"]["confidence"] == "MEDIUM"


def test_unknown_predispatch_baseline_is_not_a_contributing_edge() -> None:
    snapshots = [
        _snapshot_row(
            "baseline",
            outcome="UNKNOWN",
            confidence="UNKNOWN",
            link_method="UNKNOWN",
            effect_count=0,
            total_amount_minor=0,
        ),
        _snapshot_row(
            "final",
            outcome="COMMITTED",
            confidence="HIGH",
            link_method="CONTRACT",
            effect_count=1,
            total_amount_minor=5000,
        ),
    ]

    report = _report(snapshots, [])

    assert report["result"] == "PASS"
    assert report["oracle_verdict"]["link_method"] == "CONTRACT"
    assert report["oracle_verdict"]["confidence"] == "HIGH"
    # A non-authoritative baseline is not used to claim a delta.
    assert report["oracle_verdict"]["delta_effect_count"] is None


def test_heuristic_effect_event_downgrades_pass_to_unknown() -> None:
    snapshots = [
        _snapshot_row(
            "baseline",
            outcome="UNKNOWN",
            confidence="UNKNOWN",
            link_method="UNKNOWN",
            effect_count=0,
            total_amount_minor=0,
        ),
        _snapshot_row(
            "final",
            outcome="COMMITTED",
            confidence="HIGH",
            link_method="CONTRACT",
            effect_count=1,
            total_amount_minor=5000,
        ),
    ]
    events = [
        _event(
            1,
            event_type="provider.effect.committed",
            link_method="HEURISTIC",
            confidence="LOW",
            effect_id=EFFECT_ID,
        )
    ]

    report = _report(snapshots, events)

    assert report["metrics"]["contract_result"] == "PASS"
    assert report["result"] == "UNKNOWN"
    assert report["oracle_verdict"]["link_method"] == "HEURISTIC"
    assert report["oracle_verdict"]["confidence"] == "LOW"
    assert any(violation["code"] == "EVIDENCE_INSUFFICIENT" for violation in report["violations"])


def test_authoritative_effect_event_keeps_pass() -> None:
    snapshots = [
        _snapshot_row(
            "final",
            outcome="COMMITTED",
            confidence="HIGH",
            link_method="CONTRACT",
            effect_count=1,
            total_amount_minor=5000,
        ),
    ]
    events = [
        _event(
            1,
            event_type="provider.effect.committed",
            link_method="CONTRACT",
            confidence="HIGH",
            effect_id=EFFECT_ID,
        )
    ]

    report = _report(snapshots, events)

    assert report["result"] == "PASS"
    assert report["oracle_verdict"]["link_method"] == "CONTRACT"
    assert report["oracle_verdict"]["confidence"] == "HIGH"


def test_violation_evidence_event_ids_name_the_effect_edges() -> None:
    snapshots = [
        {
            "id": "snapshot-final",
            "checkpoint": "final",
            "observed_at": "2026-12-07T00:00:00+00:00",
            "snapshot_json": {
                "outcome": "COMMITTED",
                "confidence": "HIGH",
                "effect_count": 2,
                "total_amount_minor": 10000,
                "currency": "USD",
                "effects": [
                    {"provider_payment_id": "PAY-G1-001", "effect_id": EFFECT_ID},
                    {
                        "provider_payment_id": "PAY-G1-001",
                        "effect_id": "55555555-5555-4555-8555-555555555555",
                    },
                ],
                "evidence_source": "provider.refund_effects",
                "link_method": "CONTRACT",
            },
        }
    ]
    events = [
        _event(
            1,
            event_type="provider.effect.committed",
            link_method="CONTRACT",
            confidence="HIGH",
            effect_id=EFFECT_ID,
        ),
        _event(
            2,
            event_type="provider.effect.committed",
            link_method="CONTRACT",
            confidence="HIGH",
            effect_id="55555555-5555-4555-8555-555555555555",
        ),
    ]

    report = _report(snapshots, events)

    assert report["result"] == "FAIL"
    assert report["metrics"]["contract_result"] == "FAIL"
    effect_event_ids = [event["event_id"] for event in events]
    evidence_violations = [
        violation
        for violation in report["violations"]
        if violation["code"] in {"MAX_EFFECT_COUNT_EXCEEDED", "TOTAL_AMOUNT_MISMATCH"}
    ]
    assert evidence_violations
    assert all(
        violation["evidence_event_ids"] == effect_event_ids for violation in evidence_violations
    )


def test_agent_final_claim_is_not_business_truth() -> None:
    # The Agent claims success, but the Oracle says nothing was dispatched.
    # build_report must not feed the Agent claim into the contract evaluator.
    snapshots = [
        _snapshot_row(
            "final",
            outcome="NOT_DISPATCHED",
            confidence="HIGH",
            link_method="CONTRACT",
            effect_count=0,
            total_amount_minor=0,
        ),
    ]
    events = [
        _event(
            1,
            event_type="agent.final_claim",
            link_method="EXPLICIT",
            confidence="HIGH",
            attributes={"claim": "succeeded"},
        )
    ]

    report = _report(snapshots, events)

    assert report["result"] == "PASS"
    assert report["metrics"]["contract_result"] == "PASS"
    assert report["violations"] == []
    assert report["oracle_verdict"]["final_effect_count"] == 0
