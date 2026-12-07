"""Reconcile the persisted run verdict with the contract/causal report.

The worker's count/amount verdict is not the full contract verdict, and the
report's weakest-link aggregation can downgrade a contract PASS to UNKNOWN.
``control.runs.result`` is a projection of the latest verdict row, so the
correction is a new append-only event plus a new verdict version. Neither the
original event nor the original verdict is rewritten.
"""

from __future__ import annotations

from typing import Any

from services.api.reporting import build_report
from services.api.repository import Repository
from services.worker.store import RunStore

RECONCILABLE_RESULTS = frozenset({"PASS", "FAIL", "UNKNOWN"})


def reconcile_run_result(
    repo: Repository,
    store: RunStore,
    run_id: str,
) -> str | None:
    """Persist a report verdict that disagrees with the run projection.

    Returns the effective persisted result, or ``None`` when the projection
    already agrees or the run is not eligible for reconciliation.
    """
    report = build_report(repo, run_id)
    current = repo.get_run(run_id) or {}
    previous = current.get("result")
    reported = report.get("result")
    if (
        current.get("state") != "COMPLETED"
        or previous not in {"PASS", "FAIL"}
        or reported not in RECONCILABLE_RESULTS
        or reported == previous
        # A definitive FAIL is never relaxed to UNKNOWN by report aggregation;
        # only the weakest-link PASS->UNKNOWN downgrade is persisted here.
        or (reported == "UNKNOWN" and previous != "PASS")
    ):
        return None
    verdict: dict[str, Any] = report.get("oracle_verdict") or {}
    metrics: dict[str, Any] = report.get("metrics") or {}
    violation_codes = sorted(
        {
            str(violation.get("code"))
            for violation in report.get("violations") or []
            if isinstance(violation, dict) and violation.get("code")
        }
    )
    store.append_event(
        run_id,
        event_type="custom.run.result_reconciled",
        source_component="orchestrator",
        attempt_origin="UNKNOWN",
        link_method="CONTRACT",
        confidence="HIGH",
        attributes={
            "previous_result": previous,
            "report_result": reported,
            "contract_result": metrics.get("contract_result"),
            "causal_link_method": verdict.get("link_method"),
            "causal_confidence": verdict.get("confidence"),
            "violation_codes": violation_codes,
        },
    )
    return store.finalize_run(
        run_id,
        state="COMPLETED",
        result=reported,
        reason="contract_reconciliation",
    )
