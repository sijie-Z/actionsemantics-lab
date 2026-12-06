"""Report renderers for Gate 5: JSON, HTML and JUnit XML."""

from __future__ import annotations

import html
import json
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from typing import Any

from packages.contracts.evaluator import evaluate_contract
from packages.contracts.loader import validate_contract
from packages.contracts.models import EffectContract
from services.api.repository import Repository

REPORT_LIMITATIONS = [
    "Local single-user MVP; the control database is not tamper-proof and has no RLS.",
    "UNKNOWN oracle evidence is never upgraded to PASS or FAIL.",
    "Protocol-level coverage is profile-scoped, not full MCP conformance.",
]


def _iso(value: Any) -> str | None:
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat()
    if isinstance(value, str):
        return value
    return None


def _hash(value: str | None) -> str:
    if isinstance(value, str) and value.startswith("sha256:"):
        return value
    return "sha256:" + "0" * 64


def _snapshot(snapshots: list[dict[str, Any]], checkpoint: str) -> dict[str, Any] | None:
    for snapshot in snapshots:
        if snapshot["checkpoint"] == checkpoint:
            return snapshot
    return None


def _scope_contract_for_run(contract: EffectContract, run: dict[str, Any]) -> EffectContract:
    """Rewrite identity-field invariants for a replay's fresh sandbox.

    Replay intentionally creates new case/order/payment identifiers; the stored
    contract still names the original scope. Without this rewrite the report
    evaluator would compare a fresh Oracle snapshot against stale identity
    values and turn a valid replay into FAIL.
    """
    sandbox = (run.get("config_snapshot") or {}).get("sandbox")
    if not isinstance(sandbox, dict):
        return contract
    scoped = contract.model_copy(deep=True)
    for invariant in scoped.invariants:
        if (
            invariant.type == "field_equals"
            and invariant.field in sandbox
            and isinstance(sandbox[invariant.field], str)
        ):
            invariant.value = sandbox[invariant.field]
    return scoped


def build_report(repo: Repository, run_id: str) -> dict[str, Any]:
    run = repo.get_run(run_id)
    if run is None:
        raise KeyError(run_id)
    scenario = repo.get_scenario(run["scenario_id"])
    if scenario is None:
        raise KeyError(run["scenario_id"])
    contract_record = repo.get_contract(scenario["contract_id"])
    if contract_record is None:
        raise KeyError(scenario["contract_id"])
    events = repo.list_events(run_id)
    snapshots = repo.list_snapshots(run_id)
    baseline = _snapshot(snapshots, "baseline")
    final = _snapshot(snapshots, "final")

    baseline_json = baseline["snapshot_json"] if baseline else {}
    final_json = final["snapshot_json"] if final else {}
    baseline_effects = baseline_json.get("effect_count")
    final_effects = final_json.get("effect_count")
    baseline_amount = baseline_json.get("total_amount_minor")
    final_amount = final_json.get("total_amount_minor")
    delta_effects = None
    delta_amount = None
    if (
        baseline is not None
        and final is not None
        and final_json.get("confidence") != "UNKNOWN"
        and baseline_json.get("confidence") in {"HIGH", "MEDIUM"}
        and final_effects is not None
        and baseline_effects is not None
        and final_amount is not None
        and baseline_amount is not None
    ):
        delta_effects = int(final_effects) - int(baseline_effects)
        delta_amount = int(final_amount) - int(baseline_amount)

    result = run.get("result") or "UNKNOWN"
    if result not in {"PASS", "FAIL", "UNKNOWN", "ERROR", "CANCELLED"}:
        result = "UNKNOWN"
    raw_contract = {
        key: value for key, value in contract_record["contract"].items() if value is not None
    }
    contract = validate_contract(raw_contract)
    contract = _scope_contract_for_run(contract, run)
    # The product path does not record a canonical agent final-claim event.
    # Do not fabricate one from the persisted run result.
    verdict = evaluate_contract(contract, final_json, agent_claim=None)
    if result not in {"ERROR", "CANCELLED", "UNKNOWN"}:
        if verdict["result"] == "FAIL" or result == "FAIL":
            result = "FAIL"
        elif verdict["result"] == "UNKNOWN" or result == "UNKNOWN":
            result = "UNKNOWN"
        else:
            result = "PASS"
    started_at = _iso(run.get("started_at"))
    finished_at = _iso(run.get("finished_at"))
    duration_ms = None
    if run.get("started_at") and run.get("finished_at"):
        duration_ms = int((run["finished_at"] - run["started_at"]).total_seconds() * 1000)
    attempt_count = len({event["attempt_id"] for event in events if event.get("attempt_id")})
    final_snapshot_json = final_json or {}
    faults = [
        {
            "fault_id": row["fault_id"],
            "type": row["fault_type"],
            "layer": str(row["injection_layer"]).lower(),
            "status": row["status"],
            "scheduled_at": _iso(row.get("scheduled_at")),
            "fired_at": _iso(row.get("fired_at")),
            "completed_at": _iso(row.get("completed_at")),
            "outcome": row.get("outcome_json") or {},
        }
        for row in repo.list_fault_executions(run_id)
    ]
    report = {
        "run_id": run_id,
        "result": result,
        "verdict_version": run.get("verdict_version"),
        "run_state": run["state"],
        "protocol_profile": run["protocol_profile"],
        "scenario_hash": _hash(scenario.get("content_hash")),
        "contract_hash": _hash(contract_record["contract_row"].get("content_hash")),
        "seed": int(run["seed"]),
        "started_at": started_at,
        "finished_at": finished_at,
        "metrics": {
            "event_count": len(events),
            "effect_count": final_effects,
            "duration_ms": duration_ms,
            "baseline_effect_count": baseline_effects,
            "final_effect_count": final_effects,
            "contract_result": verdict["result"],
            "attempt_count": attempt_count,
            # Effects observed for a logical action that received more than one
            # attempt. Same-key retries remain 1; new-key retries become 2.
            "duplicate_effect_count": (
                max(0, int(delta_effects))
                if attempt_count > 1 and delta_effects is not None
                else None
            ),
        },
        "oracle_verdict": {
            "outcome": final_snapshot_json.get("outcome", "UNKNOWN"),
            "confidence": final_snapshot_json.get("confidence", "UNKNOWN"),
            "evidence_source": final_snapshot_json.get("evidence_source"),
            "observed_at": _iso(final.get("observed_at") if final else None),
            "query_version": final_snapshot_json.get("query_version"),
            "snapshot_hash": (
                _hash(final.get("snapshot_hash")) if final and final.get("snapshot_hash") else None
            ),
            "currency": final_snapshot_json.get("currency"),
            "link_method": final_snapshot_json.get("link_method", "UNKNOWN"),
            "coverage": final_snapshot_json.get("coverage")
            if isinstance(final_snapshot_json.get("coverage"), dict)
            else None,
            "visibility": final_snapshot_json.get("visibility")
            if isinstance(final_snapshot_json.get("visibility"), dict)
            else None,
            "baseline_effect_count": baseline_effects,
            "baseline_amount_minor": baseline_amount,
            "final_effect_count": final_effects,
            "final_amount_minor": final_amount,
            "delta_effect_count": delta_effects,
            "delta_amount_minor": delta_amount,
            "baseline_snapshot_id": baseline["id"] if baseline else None,
            "final_snapshot_id": final["id"] if final else None,
        },
        "violations": verdict["violations"],
        "faults": faults,
        "correlation_summary": {
            "linked_events": sum(1 for event in events if event["link_method"] != "UNKNOWN"),
            "heuristic_links": sum(1 for event in events if event["link_method"] == "HEURISTIC"),
            "unknown_links": sum(1 for event in events if event["link_method"] == "UNKNOWN"),
        },
        "limitations": REPORT_LIMITATIONS,
    }
    return report


def render_html(report: dict[str, Any]) -> str:
    verdict = report["oracle_verdict"]
    rows = "".join(
        f"<tr><th>{html.escape(str(key))}</th><td>{html.escape(json.dumps(value, ensure_ascii=False))}</td></tr>"
        for key, value in verdict.items()
    )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>ActionSemantics Report {html.escape(report["run_id"])}</title>
</head><body>
<h1>ActionSemantics Lab Report</h1>
<p>Run: <code>{html.escape(report["run_id"])}</code></p>
<p>Result: <strong>{html.escape(report["result"])}</strong></p>
<p>Protocol: {html.escape(report["protocol_profile"])} · Seed: {report["seed"]}</p>
<h2>Oracle verdict</h2><table>{rows}</table>
<h2>Limitations</h2><ul>{"".join(f"<li>{html.escape(item)}</li>" for item in report["limitations"])}</ul>
</body></html>"""


def render_junit(report: dict[str, Any]) -> str:
    suite = ET.Element(
        "testsuite",
        {
            "name": "actionsemantics-lab",
            "tests": "1",
            "failures": "1" if report["result"] == "FAIL" else "0",
            "errors": "1" if report["result"] == "ERROR" else "0",
            "skipped": "1" if report["result"] in {"UNKNOWN", "CANCELLED"} else "0",
        },
    )
    case = ET.SubElement(
        suite,
        "testcase",
        {"classname": "actionsemantics.run", "name": report["run_id"]},
    )
    if report["result"] == "FAIL":
        failure = ET.SubElement(case, "failure", {"message": "contract or effect violation"})
        failure.text = json.dumps(report["oracle_verdict"], ensure_ascii=False)
    elif report["result"] == "ERROR":
        ET.SubElement(case, "error", {"message": "run error"})
    elif report["result"] == "UNKNOWN":
        ET.SubElement(case, "skipped", {"message": "UNKNOWN evidence is not a pass"})
    elif report["result"] == "CANCELLED":
        ET.SubElement(case, "skipped", {"message": "run cancelled"})
    return ET.tostring(suite, encoding="unicode", xml_declaration=True)
