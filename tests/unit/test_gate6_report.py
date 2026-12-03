"""Gate 6 report escaping tests."""

from __future__ import annotations

import pytest

from services.api.reporting import render_html

pytestmark = [pytest.mark.unit, pytest.mark.security]


def test_html_report_escapes_untrusted_values() -> None:
    report = {
        "run_id": '<script>alert("run")</script>',
        "result": "FAIL",
        "protocol_profile": "<img src=x onerror=alert(1)>",
        "seed": 1,
        "oracle_verdict": {
            "outcome": "<svg/onload=alert(1)>",
            "confidence": "UNKNOWN",
            "final_effect_count": 0,
            "final_amount_minor": 0,
            "delta_effect_count": None,
            "link_method": "UNKNOWN",
        },
        "limitations": ["<script>alert('limit')</script>"],
    }
    html = render_html(report)
    assert "<script>" not in html
    assert "<img" not in html
    assert "<svg" not in html
    assert "&lt;script&gt;" in html
    assert "&lt;img" in html
