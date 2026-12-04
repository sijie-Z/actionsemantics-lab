# Post-v0.1.0 audit batch 5 — residuals

**Branch:** `fix/audit-batch5`
**Issue:** #33

## Fixed

### Evidence / report

- A run with no final snapshot no longer fabricates `started_at`,
  `finished_at`, `observed_at` or `provider.refund_effects`; those fields are
  `null` (report schema updated). `metrics.effect_count` is `null` without a
  final snapshot.
- Runtime faults now reject unsupported triggers, `max_fires != 1` and attempt
  targets outside `1..attempts` before a run is inserted.
- Worker events carry explicit provenance:
  - `server.downstream.accepted` only for positive tool statuses and is labeled
    `worker_observed_tool_response`; negative responses use
    `custom.server.downstream.rejected`.
  - `provider.effect.*` carries `provenance=oracle_derived`.
- LLM preflight failures preserve a pending cancellation as `CANCELLED` instead
  of overwriting it with ERROR/UNKNOWN.

### UI / auth

- Run detail loads the run first, then events/timeline/report independently;
  request sequencing + AbortController discard stale polls, successful polls
  clear stale errors, the “Run not found” state has Retry/Back, and Replay is
  disabled until terminal.
- Project switch clears contract/scenario so Start cannot submit a scenario from
  the previous project.
- `logout()` now checks the HTTP response and surfaces failures instead of
  redirecting with a live session cookie.
- Async error notices use `role="alert"`; narrow viewports get horizontally
  scrollable tables.

### Tests / CI / docs

- `tests/unit/test_dns_pin.py` is marked `unit`; `--strict-markers` is enabled;
  the DB-backed integration CI job now runs the full `pytest -q` suite so no
  marker group can silently stay unselected.
- `.dockerignore` excludes `.env*`, keys/certs and `secrets/`.
- Supply-chain license normalization treats `GPLv3`/`GNU General Public License`
  as DISALLOWED.
- Docs: template0 bootstrap, provider overlay, retention env, full-suite CI
  lane, nine real jobs vs unimplemented dependency-review/AI-review, historical
  evidence labeled as snapshots; broken `gate4_correlation.md` /
  `security_model.md` paths corrected; README release contradictions removed.

## Verification

```text
uv run pytest -q
183 passed in 162.57s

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

## Remaining residuals

- `fault_plan.trigger`/`at_ms` are now validated for the executable subset but
  still not driven by a live event-gated scheduler; full catalog S-004/S-005
  execution remains outside the product subset.
- `server.downstream.accepted`/`provider.effect.*` remain worker-recorded (now
  provenance-labeled) rather than emitted by the target/payment process.
- UI title/route announcements, full request cancellation across every form, and
  some visual/contrast polish remain.
- Historical `_GATE_EVIDENCE/raw` snapshots remain point-in-time; current CI is
  authoritative.
- Two local PostgreSQL processes remain a single-node setup, not managed HA.
