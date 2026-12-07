"""Gate 4: report verdict reconciliation is persisted append-only.

The report can disagree with ``control.runs.result`` even when both are
definitive: the worker records a count/amount verdict first, and the report
aggregates the full contract plus the weakest causal edge. Reconciliation must
persist a PASS->UNKNOWN downgrade too, otherwise the run projection contradicts
the report.
"""

from __future__ import annotations

from typing import Any, cast

import pytest

from services.api import reconciliation

pytestmark = pytest.mark.unit


class _Repo:
    def __init__(self, state: str, result: str) -> None:
        self.run: dict[str, Any] = {"state": state, "result": result}

    def get_run(self, run_id: str) -> dict[str, Any]:
        return self.run


class _Store:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.finalized: list[dict[str, Any]] = []

    def append_event(self, run_id: str, **kwargs: Any) -> None:
        self.events.append((run_id, kwargs))

    def finalize_run(self, run_id: str, **kwargs: Any) -> str:
        self.finalized.append({"run_id": run_id, **kwargs})
        return str(kwargs["result"])


def _report(result: str, *, link: str = "HEURISTIC", confidence: str = "LOW") -> dict[str, Any]:
    return {
        "result": result,
        "metrics": {"contract_result": "PASS"},
        "oracle_verdict": {"link_method": link, "confidence": confidence},
        "violations": [{"code": "EVIDENCE_INSUFFICIENT"}],
    }


def test_pass_downgrade_to_unknown_is_persisted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reconciliation, "build_report", lambda repo, run_id: _report("UNKNOWN"))
    store = _Store()

    effective = reconciliation.reconcile_run_result(
        cast(Any, _Repo("COMPLETED", "PASS")), cast(Any, store), "run-1"
    )

    assert effective == "UNKNOWN"
    assert store.finalized == [
        {
            "run_id": "run-1",
            "state": "COMPLETED",
            "result": "UNKNOWN",
            "reason": "contract_reconciliation",
        }
    ]
    assert len(store.events) == 1
    run_id, event = store.events[0]
    assert run_id == "run-1"
    assert event["event_type"] == "custom.run.result_reconciled"
    assert event["attributes"]["previous_result"] == "PASS"
    assert event["attributes"]["report_result"] == "UNKNOWN"
    assert event["attributes"]["contract_result"] == "PASS"
    assert event["attributes"]["causal_link_method"] == "HEURISTIC"
    assert event["attributes"]["causal_confidence"] == "LOW"
    assert event["attributes"]["violation_codes"] == ["EVIDENCE_INSUFFICIENT"]


def test_agreement_does_not_append_a_correction(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reconciliation, "build_report", lambda repo, run_id: _report("PASS"))
    store = _Store()

    effective = reconciliation.reconcile_run_result(
        cast(Any, _Repo("COMPLETED", "PASS")), cast(Any, store), "run-1"
    )

    assert effective is None
    assert store.events == []
    assert store.finalized == []


def test_fail_is_not_relaxed_to_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reconciliation, "build_report", lambda repo, run_id: _report("UNKNOWN"))
    store = _Store()

    effective = reconciliation.reconcile_run_result(
        cast(Any, _Repo("COMPLETED", "FAIL")), cast(Any, store), "run-1"
    )

    assert effective is None
    assert store.events == []
    assert store.finalized == []


def test_non_terminal_run_is_not_reconciled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reconciliation, "build_report", lambda repo, run_id: _report("UNKNOWN"))
    store = _Store()

    effective = reconciliation.reconcile_run_result(
        cast(Any, _Repo("RUNNING", "PASS")), cast(Any, store), "run-1"
    )

    assert effective is None
    assert store.events == []
    assert store.finalized == []
