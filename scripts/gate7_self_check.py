"""Formal Gate 7 six-step self-check for ActionSemantics Lab.

Runs one existing acceptance test per exact-workflow step and writes a
machine-readable + human-readable matrix. It does not replace the individual
Gate evidence; it proves the six steps still pass at the Gate 7 commit.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "_GATE_EVIDENCE" / "raw"
STEPS = [
    (
        "a_profile_scoped_write",
        "Profile-scoped stateful write + idempotency",
        "tests/integration/test_gate1.py::test_normal_refund_idempotency_and_mismatch",
    ),
    (
        "b_request_stream_close_cancel",
        "Request-level stream close/cancel observation",
        "tests/protocol/test_sse_cancel.py::test_modern_sse_stream_close_cancels_handler",
    ),
    (
        "c_post_commit_response_loss",
        "Post-commit response loss",
        "tests/integration/test_gate2.py::test_post_commit_response_loss_keeps_effect",
    ),
    (
        "d_late_commit_read_lag",
        "Detached late commit + read lag",
        "tests/integration/test_gate2.py::test_detached_late_commit_and_read_lag",
    ),
    (
        "e_independent_oracle",
        "Independent durable-effect Oracle",
        "tests/integration/test_gate1.py::test_contract_evaluator_passes_real_normal_refund",
    ),
    (
        "f_unified_timeline",
        "Unified protocol + backend causal timeline",
        "tests/integration/test_gate5.py::test_run_events_timeline_report_and_list",
    ),
]


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    for key, label, nodeid in STEPS:
        started = time.time()
        result = subprocess.run(
            [sys.executable, "-m", "pytest", nodeid, "-q"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
        duration = round(time.time() - started, 2)
        rows.append(
            {
                "step": key,
                "label": label,
                "nodeid": nodeid,
                "exit_code": result.returncode,
                "duration_seconds": duration,
                "status": "PASS" if result.returncode == 0 else "FAIL",
                "tail": "\n".join((result.stdout + result.stderr).strip().splitlines()[-4:]),
            }
        )
    payload = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "commit": subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True
        ).stdout.strip(),
        "steps": rows,
        "pass_count": sum(1 for row in rows if row["status"] == "PASS"),
        "total": len(rows),
    }
    (OUT / "gate7_self_check.json").write_text(
        json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    lines = [
        "# Gate 7 six-step self-check",
        "",
        f"Commit: `{payload['commit']}`",
        f"Generated: {payload['generated_at']}",
        "",
        "| Step | Result | Duration | Test |",
        "|---|---|---:|---|",
    ]
    for row in rows:
        lines.append(
            f"| {row['label']} | **{row['status']}** | {row['duration_seconds']}s | "
            f"`{row['nodeid']}` |"
        )
    lines += ["", f"**{payload['pass_count']}/{payload['total']} steps passed**", ""]
    (OUT / "gate7_self_check.md").write_text(
        "\n".join(lines), encoding="utf-8", newline="\n"
    )
    print("\n".join(lines))
    return 0 if payload["pass_count"] == payload["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
