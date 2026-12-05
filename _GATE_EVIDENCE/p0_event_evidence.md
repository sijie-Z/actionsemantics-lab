# P0 batch — event-gated retries and producer evidence

> Historical slice. Batch 3 supersedes the best-effort component-evidence path
> described here with durable capabilities and the provider outbox; see
> `_GATE_EVIDENCE/p0_producer_evidence.md`.

**Branch:** `feat/p0-event-gating`
**Issue:** #33

## What changed

### P0.1 — event-gated retry subset

- Retry/duplicate faults with trigger `server.downstream.accepted` now execute
  attempt 2+ only when that event was actually observed from a positive tool
  response. Otherwise the worker appends `custom.fault.trigger_unmatched` and
  observes the run without the retry.
- Retry `at_ms` is honored as a bounded delay between attempts.
- Fault trigger allow-list, `max_fires=1` and attempt-target validation remain
  enforced before run insertion.

This is still a subset: `close_client_sse`, full S-004 blind-retry and
attempt-targeted multi-fault timing are not executed by a live scheduler.

### P0.2 — component-originated evidence (reference path)

- The API exposes `POST /internal/run-events/{run_id}` with per-run,
  per-producer capabilities (`mcp_server`, `payment_simulator`).
- With `ASL_COMPONENT_EVIDENCE=true` (canonical Compose value; `env_flag` also
  accepts `1`, `yes` and `on`):
  - the MCP server appends `server.downstream.accepted` (or
    `custom.server.downstream.rejected`) after the downstream response;
  - the Payment Simulator appends `provider.effect.committed` for inline
    commits, `custom.provider.effect.accepted` for detached acceptance, and
    `custom.provider.effect.rejected` on rejection; detached commits emit
    `provider.effect.committed` from the commit timer;
  - the worker skips its duplicate `server.downstream.accepted`,
    `server.execution.accepted` and provider verdict events.
- Capabilities are split: the MCP token cannot append provider events and the
  Payment token cannot append server events. Tokens are removed in the worker
  `finally`.
- Without component mode (most unit tests), the worker's provenance-labelled
  fallback remains. Crash/recovery provider evidence remains `oracle_derived`.
- Compose attaches the Control API to `asl-payment` so the Payment Simulator can
  reach the ingest endpoint, and sets `ASL_COMPONENT_EVIDENCE=true` /
  `ASL_COMPONENT_EVIDENCE_BASE_URL=http://api:8080` (`infra/compose.dev.yml`).

## Verification

```text
uv run pytest -q
184 passed in 215.60s

uv run ruff check .
All checks passed!

uv run mypy services tests packages
Success: no issues found in 86 source files
```

`test_component_evidence_originates_from_mcp` runs a real MCP + Payment path
with component mode and asserts exactly one component-sourced server event and
one component-sourced provider commit event.

## Remaining P0

- Full event-gated fault scheduler and S-004/S-005 execution.
- Proxy-originated evidence into the control event log.
- Run-scoped Oracle hardening / PENDING_VISIBILITY.
- Single authoritative verdict evaluation.
