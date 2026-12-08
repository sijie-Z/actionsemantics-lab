from __future__ import annotations

import pytest

from services.proxy.benchmark import percentile, summarize


def test_percentile_interpolates_between_ranks() -> None:
    values = [10.0, 20.0, 30.0, 40.0]
    assert percentile(values, 0) == 10.0
    assert percentile(values, 50) == 25.0
    assert percentile(values, 95) == 38.5
    assert percentile(values, 100) == 40.0


def test_percentile_single_sample_and_errors() -> None:
    assert percentile([7.5], 95) == 7.5
    with pytest.raises(ValueError):
        percentile([], 50)
    with pytest.raises(ValueError):
        percentile([1.0], 101)


def test_summarize_reports_count_mean_and_tail() -> None:
    summary = summarize([4.0, 1.0, 3.0, 2.0])
    assert summary == {
        "count": 4,
        "mean_ms": 2.5,
        "p50_ms": 2.5,
        "p95_ms": 3.85,
        "p99_ms": 3.97,
        "max_ms": 4.0,
    }
