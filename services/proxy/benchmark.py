"""Latency percentile helpers for the proxy p95 benchmark (NFR-011)."""

from __future__ import annotations

from math import ceil, floor


def percentile(sorted_values: list[float], p: float) -> float:
    """Linearly interpolated percentile over an already-sorted sample.

    ``p`` is 0–100. The empty sample and out-of-range percentiles are errors so
    a benchmark cannot silently report a meaningless number.
    """
    if not sorted_values:
        raise ValueError("percentile requires at least one sample")
    if not 0 <= p <= 100:
        raise ValueError("percentile must be between 0 and 100")
    if len(sorted_values) == 1:
        return float(sorted_values[0])
    rank = (len(sorted_values) - 1) * (p / 100.0)
    lower = floor(rank)
    upper = ceil(rank)
    if lower == upper:
        return float(sorted_values[lower])
    fraction = rank - lower
    return float(sorted_values[lower] + (sorted_values[upper] - sorted_values[lower]) * fraction)


def summarize(latencies_ms: list[float]) -> dict[str, float | int]:
    """Return count/mean/max and p50/p95/p99 for a latency sample."""
    ordered = sorted(float(value) for value in latencies_ms)
    return {
        "count": len(ordered),
        "mean_ms": round(sum(ordered) / len(ordered), 3),
        "p50_ms": round(percentile(ordered, 50), 3),
        "p95_ms": round(percentile(ordered, 95), 3),
        "p99_ms": round(percentile(ordered, 99), 3),
        "max_ms": round(ordered[-1], 3),
    }
