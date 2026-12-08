# Proxy p95 benchmark (NFR-011)

**Date:** 2026-12-09
**Branch:** `feat/proxy-p95-benchmark` (base `develop` `f16e9d8`)
**Scope:** close the PRD NFR-011 gap ("proxy p95 < 50 ms; no formal p95
benchmark"). Not a Gate; Gates 0–7 remain `PASS`/`SUPERVISOR_REVIEWED`.

## Method

`scripts/benchmark_proxy.py` starts two loopback ASGI servers: a minimal
upstream responding to `POST /mcp` with a JSON-RPC result, and the proxy under
test. It performs 20 warm-up calls, then 200 sequential keep-alive `POST /mcp`
requests, timing each with `time.perf_counter()`. `services/proxy/benchmark.py`
computes linearly interpolated p50/p95/p99 and the mean/max; the process exits
non-zero when p95 exceeds 50 ms (`--no-gate` disables the gate).

Two proxy modes are measured:

- `--proxy strict` (default): the production protocol-aware proxy
  (`services/proxy/app.py`) built with the modern protocol profile. Each request
  carries `MCP-Protocol-Version: 2026-07-28`, `Mcp-Method: initialize` and the
  required `Accept` values, so the modern header/body validation path runs.
- `--proxy spike`: the Gate 0 transparent proxy (`services/proxy/spike.py`)
  with a plain `tools/call` payload and no MCP headers.

## Results

Command: `uv run python scripts/benchmark_proxy.py --proxy <mode> --requests 200 --warmup 20`

Strict (production proxy, modern validation):

| Run | p50 ms | p95 ms | p99 ms | Gate (p95 ≤ 50 ms) | Raw |
|---|---|---|---|---|---|
| 1 | 12.170 | 17.916 | 20.442 | PASS | `_GATE_EVIDENCE/raw/proxy_benchmark_strict_run1.json` |
| 2 | 7.205 | 14.313 | 16.708 | PASS | `_GATE_EVIDENCE/raw/proxy_benchmark_strict_run2.json` |
| 3 | 9.104 | 19.021 | 21.813 | PASS | `_GATE_EVIDENCE/raw/proxy_benchmark_strict_run3.json` |

Spike (Gate 0 transparent proxy):

| Run | p50 ms | p95 ms | p99 ms | Gate (p95 ≤ 50 ms) | Raw |
|---|---|---|---|---|---|
| 1 | 7.900 | 13.707 | 14.774 | PASS | `_GATE_EVIDENCE/raw/proxy_benchmark_spike_run1.json` |
| 2 | 7.739 | 14.001 | 15.191 | PASS | `_GATE_EVIDENCE/raw/proxy_benchmark_spike_run2.json` |
| 3 | 7.500 | 10.891 | 13.508 | PASS | `_GATE_EVIDENCE/raw/proxy_benchmark_spike_run3.json` |

All runs were on the same Windows host after the reviewer's concurrent suites
finished; both proxy paths stayed well under the 50 ms NFR target. A reviewer
paired probe measured direct p95 1.6–2.8 ms vs proxied p95 11.2–22.1 ms under
load, corroborating the added hop latency.

## Verification

- `uv run pytest tests/unit/test_proxy_benchmark.py -q` → 3 passed (percentile
  interpolation, single-sample/error cases, summary shape).
- `uv run ruff check .` / `ruff format --check .` / `uv run mypy services tests
  packages` → exit 0.
- Full suite: the first executor run (3 failed / 455 passed) was fully host-saturated by two concurrent reviewer suites and Compose builds; every failure was a 20 s `_wait_run` timeout. The reviewer's serialized run passed **458 passed, 4 warnings in 852.86 s**; the idle-host executor rerun then passed **458 passed, 5 warnings in 811.10 s**.

## Independent review

**Verdict: PASS** for the benchmark logic and gates at
`ce7e70521efeeb12d3f93dbcd93b1246ed8f80ec`, from a fresh SSH clone. The
reviewer confirmed the manifest (922 files) and the seven-file diff first, then
ran adversarial probes: `--requests 0` exits 1, a 500 upstream raises, a 200
with a wrong payload raises, a tiny threshold exits 1 while `--no-gate` exits 0,
and the proxy metrics show identical request/upstream body hashes, proving the
proxy hop was traversed. It reproduced three benchmark runs under 100% host
saturation: two passed (p95 21.4/21.8 ms) and one failed honestly (p95 198 ms,
exit 1); confirmation runs after load passed, and a paired direct-vs-proxy
probe measured direct p95 1.6–2.8 ms vs proxied 11.2–22.1 ms. Its serialized
full suite passed **458 passed, 4 warnings in 852.86 s**.

Findings and dispositions:

- NFR-011 was originally marked DONE using only the Gate 0 transparent proxy.
  The reviewer flagged that the production strict proxy was not measured; this
  batch adds `--proxy strict` (production proxy with modern header/body
  validation) and measures both paths. NFR-011 is DONE on the local benchmark
  evidence for both.
- `scripts/benchmark_proxy.py` tripped PYI034 (`__enter__` return type) when
  linted explicitly; fixed with `Self` (the default gate excludes `scripts/`).
- Raw JSON existed only for the implementer's first run; all three archived runs
  are now committed under `_GATE_EVIDENCE/raw/proxy_benchmark_spike_run{1,2,3}.json`.
- The executor concurrent full-suite run failed 3 timing tests under saturation
  (all `_wait_run` timeouts); the reviewer's serialized run passed 458. The
  evidence discloses both.

Artifacts: `_GATE_EVIDENCE/raw/proxy_benchmark_supervisor_*` and
`proxy_benchmark_supervisor_artifact_sha256.txt` (51 files).

## Limitations

- The benchmark measures loopback on one Windows host, not CI hardware; it is a
  point-in-time local measurement, not a continuous SLO monitor, and is not run
  in CI (performance gates are flaky on shared runners).
- It benchmarks both proxy implementations with a minimal upstream on loopback:
  the production strict proxy with modern headers and an `initialize` call, and
  the Gate 0 transparent proxy. The upstream is not a real MCP server, the
  payload is small JSON (no large-body/SSE streaming latency), and Compose
  container networking is not measured. These are local point-in-time numbers,
  not a CI SLO.
- Windows timer granularity and host load affect individual samples; the
  percentile gate uses 200 requests and three repetitions to reduce noise.
