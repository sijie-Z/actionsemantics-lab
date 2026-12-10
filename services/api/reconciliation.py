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
from services.oracle.registry import get_oracle_adapter
from services.worker.store import RunStore

RECONCILABLE_RESULTS = frozenset({"PASS", "FAIL", "UNKNOWN"})
TERMINAL_ORACLE_OUTCOMES = frozenset(
    {"NOT_DISPATCHED", "COMMITTED", "FAILED_CONFIRMED", "CANCELLED_BEFORE_COMMIT"}
)


def reconcile_late_provider_evidence(
    repo: Repository,
    store: RunStore,
    run_id: str,
    *,
    provider_event_id: str | None = None,
) -> str | None:
    """Append a verdict for a worker-lost run whose provider effect landed late.

    Only a run recovered as ``ERROR`` with ``error_code=WORKER_LOST`` is
    eligible. The Oracle is re-read at the late event's point in time; an
    authoritative terminal outcome appends a new verdict with a later
    watermark. The original UNKNOWN verdict is never rewritten.
    """

    current = repo.get_run(run_id) or {}
    if current.get("state") != "ERROR" or current.get("error_code") != "WORKER_LOST":
        return None
    config = current.get("config_snapshot")
    snapshot_config = config if isinstance(config, dict) else {}
    initial = snapshot_config.get("initial_state")
    initial_state = initial if isinstance(initial, dict) else {}
    case_id = initial_state.get("refund_case_id")
    order_id = initial_state.get("order_id")
    if not isinstance(case_id, str) or not case_id:
        return None
    action_id = store.latest_logical_action_id(run_id)
    if action_id is None:
        return None

    oracle = get_oracle_adapter()
    snapshot = oracle.snapshot(case_id, run_id=run_id, order_id=order_id)
    outcome = snapshot.get("outcome")
    if (
        outcome not in TERMINAL_ORACLE_OUTCOMES
        or snapshot.get("confidence") not in {"HIGH", "MEDIUM"}
        or snapshot.get("link_method") not in {"EXPLICIT", "CONTRACT"}
    ):
        return None
    expected_raw = (snapshot_config.get("expected_contract") or {}).get(
        "expected_effect_count_for_this_arm", 1
    )
    try:
        expected = int(expected_raw)
    except (TypeError, ValueError):
        expected = 1
    effect_count = int(snapshot.get("effect_count") or 0)
    result = "PASS" if effect_count == expected else "FAIL"

    store.record_snapshot(
        run_id,
        logical_action_id=action_id,
        checkpoint="final",
        snapshot=snapshot,
    )
    store.append_event(
        run_id,
        event_type="custom.run.result_reconciled",
        source_component="orchestrator",
        attempt_origin="UNKNOWN",
        link_method="CONTRACT",
        confidence="HIGH",
        attributes={
            "previous_result": current.get("result"),
            "reconciliation_result": result,
            "reason": "late_provider_evidence",
            "provider_event_id": provider_event_id,
            "oracle_outcome": outcome,
            "effect_count": effect_count,
            "expected_effect_count": expected,
        },
    )
    return store.finalize_run(
        run_id,
        state="COMPLETED",
        result=result,
        reason="late_provider_evidence",
    )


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
