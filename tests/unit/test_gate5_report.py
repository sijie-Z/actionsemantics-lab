"""Gate 5 report rendering unit tests (UNKNOWN must not render as PASS)."""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from services.api.reporting import REPORT_LIMITATIONS, render_html, render_junit

pytestmark = pytest.mark.unit


def _report(result: str) -> dict[str, object]:
    return {
        "run_id": "00000000-0000-0000-0000-000000000001",
        "result": result,
        "protocol_profile": "mcp-http-2026-07-28",
        "seed": 7102026,
        "oracle_verdict": {
            "outcome": "UNKNOWN",
            "confidence": "UNKNOWN",
            "evidence_source": "provider.refund_effects",
            "baseline_effect_count": 0,
            "baseline_amount_minor": 0,
            "final_effect_count": 0,
            "final_amount_minor": 0,
            "delta_effect_count": None,
            "delta_amount_minor": None,
            "baseline_snapshot_id": None,
            "final_snapshot_id": None,
        },
        "limitations": list(REPORT_LIMITATIONS),
    }


def test_html_unknown_is_not_pass() -> None:
    html = render_html(_report("UNKNOWN"))
    assert "UNKNOWN" in html
    assert "<p>Result: <strong>UNKNOWN</strong></p>" in html
    assert "<p>Result: <strong>PASS</strong></p>" not in html
    # The production limitations text mentions PASS in a negated sentence; that
    # must not be mistaken for a passing result.
    assert any("PASS" in item for item in REPORT_LIMITATIONS)


def test_junit_unknown_is_skipped_not_pass() -> None:
    root = ET.fromstring(render_junit(_report("UNKNOWN")))
    assert root.attrib["skipped"] == "1"
    assert root.find("testcase/skipped") is not None
    assert root.find("testcase/failure") is None
