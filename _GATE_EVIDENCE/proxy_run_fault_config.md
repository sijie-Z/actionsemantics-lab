# Standalone proxy run-level fault configuration

**Date:** 2026-12-10
**Branch:** `feat/proxy-run-faults` (base `develop` `3eb406d`)
**Scope:** the last run-scoped capability the standalone proxy lacked: applying
a run's proxy-layer fault. Gates 0–7 remain `PASS`/`SUPERVISOR_REVIEWED`.

## What changed

- `services/proxy/evidence.py`: `ProxyFaultConfig` fetches
  `GET {ASL_PROXY_EVIDENCE_URL}/internal/runs/{run_id}/proxy-config` with the
  evidence bearer (the same trust boundary as evidence ingest), caches per run
  for 60 s, bounds the cache, and treats fetch errors/malformed bodies as "no
  fault" so forwarding never fails because the control plane is unavailable.
- `services/proxy/app.py`: when no static fault is configured and a request
  carries a valid `X-ASL-Run-Id`, the proxy resolves that run's fault and
  applies the existing match/max_fires logic; fire counters are now keyed per
  run and fault id instead of one static counter. Static `fault=` behavior is
  unchanged.
- `services/api/app.py`: `GET /internal/runs/{run_id}/proxy-config` returns the
  run's first proxy-layer fault from the sealed config snapshot, normalising
  `params.method` to `tools/call`; it requires the proxy evidence bearer
  (503 unconfigured, 401 otherwise) and 404s unknown runs.
- `docs/04_api/openapi.yaml` documents the endpoint (20 paths); the security
  matrix test now covers it with the route's real method.

## Verification

| Check | Result |
|---|---|
| `uv run pytest tests/unit/test_proxy_fault_config.py tests/protocol/test_proxy_run_faults.py -q` | 7 passed in 4.28 s |
| `uv run pytest tests/integration/test_proxy_evidence_ingest.py tests/integration/test_gate6_security.py::test_every_non_health_api_endpoint_requires_401 -q` | 7 passed in 78.72 s |
| `uv run pytest -q` | 524 passed, 4 warnings in 897.91 s |
| `validate_specs.py` | ALL STATIC CHECKS PASSED; OpenAPI 20 paths |
| ruff / format / mypy | exit 0 |

The protocol test proves the fetched fault fires exactly once then forwards on
the next request, and that requests without a run id are never faulted.

## Limits

- Only the first proxy-layer fault is applied, matching the in-process
  `proxy_faults[0]` behavior.
- Faults still apply to JSON-RPC POST calls only, not GET/DELETE.
- The config cache is 60 s; a run's fault plan is immutable after creation, so
  this is a latency/availability trade-off, not a correctness race.
- Fetch failure fails open (request forwarded without a fault); this favors
  availability over injection guarantees for the standalone proxy.
- The standalone proxy still needs the caller to send `X-ASL-Run-Id`; direct
  clients that omit it get transparent forwarding only.
