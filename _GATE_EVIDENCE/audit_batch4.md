# Post-v0.1.0 audit batch 4

**Branch:** `fix/audit-batch4`
**Issue:** #33

## Fixed from the second independent audit

### Isolation / retention

- Bootstrap builds `asl_run_template` from `template0` and applies migrations +
  roles + seed into it; it no longer clones the live application database or
  drops the template before a verified replacement. Schema drift fails loudly
  and requires the explicit `ASL_RUN_TEMPLATE_REFRESH=1` operator step.
- The Payment recovery sweeper excludes `asl_run_template`, so it cannot hold a
  template connection (blocking clones) or mutate template effects.
- Delayed read-model refresh now carries `run_id`, so `delay_visibility` writes
  the projection inside the isolated run database.
- Non-replay runs provision their Scenario `initial_state` into isolated run
  DBs; replay no longer writes a throwaway sandbox into the base database when
  the database profile is enabled. Profile-enabled services reject missing run
  IDs (`RUN_DB_REQUIRED`) instead of silently falling back to shared data.
- Retention reports orphaned databases, tolerates per-instance failures and
  refuses to report a silent success when the profile is enabled but no admin
  target is configured. The CLI bootstraps its import path and runs from the
  repo root.
- Template files are refreshed only via explicit bootstrap; existing run DBs are
  retained.

### Evidence / verdicts

- Persisted `UNKNOWN` is no longer upgraded to `FAIL` by report recomputation.
- The report no longer fabricates an agent final claim from the run result.
- Worker and evaluator both require `link_method` EXPLICIT/CONTRACT for
  authoritative verdicts; the evaluator rejects `NOT_DISPATCHED` with positive
  effects and enforces `max_effects_per_action` when no explicit invariant
  exists.
- A dispatch fence is only synthesized when the observed effect count/amount is
  zero; otherwise the Oracle observation is preserved.
- The worker gates `server.execution.accepted` on a positive tool status and
  skips it on the crash-after-success path.
- Replay of proxy-layer faults is rejected (422) rather than simulating a proxy
  response loss without a proxy.
- Control-API export asserts the report result, not the persisted count verdict.
- Contract reconciliation: after a worker run, the API recomputes the contract
  report; a disagreement between PASS/FAIL results is persisted with an
  append-only `custom.run.result_reconciled` event, so Runs/Matrix do not keep a
  stale PASS when the contract says FAIL.
- Cancelled runs are recovered as CANCELLED; terminal finalization no longer
  overwrites an already-CANCELLED run. Compose can recover all nonterminal runs
  at startup (`ASL_RECOVER_ALL_ON_STARTUP=true`).

### API / security / UI

- The internal run proxy now requires a per-run secret capability, strips
  authorization/cookie headers, caps bodies, and removes its entry in `finally`.
- Probe and proxy-fault paths pin validated DNS addresses; proxy runs use a
  configured internal API base rather than the request Host.
- Fault `layer`/`type` mismatches return 422 before a QUEUED run is inserted.
- Invalid UUID query parameters return 400; bodies over 1 MiB return 413;
  non-ASCII bearer tokens return 401 instead of 500.
- Payment Simulator moves to a dedicated `asl-payment` network (MCP + PostgreSQL
  only); proxy cannot reach it directly.
- Matrix rows now include `project_id`, so same-named contracts in different
  projects cannot collapse into one cell.
- Demo detail renders the real dataset index, PASS/UNKNOWN fixture summaries and
  event counts are internally consistent, and the test checks link counts.
- Async error notices use `role="alert"`; responsive tables scroll horizontally.

## Verification

```text
uv run pytest -q
183 passed in 136.33s

uv run ruff check .
All checks passed!

uv run mypy services tests packages
Success: no issues found in 86 source files

pnpm lint
exit 0

pnpm --filter @asl/web test
exit 0

pnpm --filter @asl/web build
exit 0

docker compose -f infra/compose.dev.yml -f infra/compose.provider-isolated.yml config --quiet
exit 0
```

## Remaining findings (not claimed fixed)

- Full event provenance is still partly orchestrator-derived
  (`server.downstream.accepted`, `provider.effect.committed`), though the
  response-loss and dispatch paths are now gated.
- Runtime `fault_plan.trigger`/`at_ms` event gating is not fully applied; the
  product path executes a documented subset and rejects others.
- UI run-detail load remains all-or-nothing, request sequencing and some
  accessibility/theme gaps remain.
- Docs/CI artifacts from the pre-audit release (CI raw evidence, traceability
  counts) still need a dedicated historical-label cleanup.
- Two local PostgreSQL processes are not a managed HA failure domain.
