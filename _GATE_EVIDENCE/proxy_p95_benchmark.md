# Proxy p95 benchmark (NFR-011)

**Date:** 2026-12-09
**Branch:** `feat/proxy-p95-benchmark` (base `develop` `f16e9d8`)
**Scope:** close the PRD NFR-011 gap ("proxy p95 < 50 ms; no formal p95
benchmark"). Not a Gate; Gates 0–7 remain `PASS`/`SUPERVISOR_REVIEWED`.

## Method

`scripts/benchmark_proxy.py` starts two loopback ASGI servers: a minimal
upstream responding to `POST /mcp` with a JSON-RPC result, and the transparent
proxy from `services/proxy/spike.py`. It performs 20 warm-up calls, then 200
sequential keep-alive `POST /mcp` requests through the proxy, timing each with
`time.perf_counter()`. `services/proxy/benchmark.py` computes linearly
interpolated p50/p95/p99 and the mean/max; the process exits non-zero when p95
exceeds 50 ms (`--no-gate` disables the gate).

## Results

Command: `uv run python scripts/benchmark_proxy.py --requests 200 --warmup 20`

| Run | p50 ms | p95 ms | p99 ms | Max ms | Gate (p95 ≤ 50 ms) |
|---|---|---|---|---|---|
| 1 (with `--json-out`) | 7.469 | 14.357 | 15.538 | 16.330 | PASS |
| 2 | 6.864 | 11.135 | 12.617 | — | PASS |
| 3 | 7.135 | 14.691 | 16.246 | — | PASS |

All runs were on the same Windows host with other development stacks running;
the proxy hop stayed well under the 50 ms NFR target.

## Verification

- `uv run pytest tests/unit/test_proxy_benchmark.py -q` → 3 passed (percentile
  interpolation, single-sample/error cases, summary shape).
- `uv run ruff check .` / `ruff format --check .` / `uv run mypy services tests
  packages` → exit 0.
- Full suite: executor rerun in progress on this branch; CI `test`/`integration` also run it.

## Limitations

- The benchmark measures loopback on one Windows host, not CI hardware; it is a
  point-in-time local measurement, not a continuous SLO monitor, and is not run
  in CI (performance gates are flaky on shared runners).
- It benchmarks the Gate 0 transparent proxy (`services/proxy/spike.py`), not
  the Compose standalone proxy container; the request body is a small JSON-RPC
  call, so large-payload/SSE streaming latency is out of scope.
- Windows timer granularity and host load affect individual samples; the
  percentile gate uses 200 requests and three repetitions to reduce noise.
