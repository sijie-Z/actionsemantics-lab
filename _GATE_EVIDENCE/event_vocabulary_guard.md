# Event vocabulary drift guard

**Date:** 2026-12-10
**Branch:** `feat/event-vocabulary-guard` (base `develop`)
**Scope:** prevent a repeat of the reviewer-caught defect where
`proxy.request.rejected` was emitted and persisted but missing from the event
catalog and schema. Gates 0–7 remain `PASS`/`SUPERVISOR_REVIEWED`.

## What changed

- `tests/unit/test_event_vocabulary.py` (6 tests):
  - parses the event catalog table and the `event.schema.json` enum and asserts
    they agree (56 types after the follow-up registration below);
  - scans every `services/**/*.py` for literal `emit("<type>", …)` and
    `append_event(event_type="<type>", …)` calls and asserts each type is in
    both the catalog and the schema. Today 25 literal types are used; the test
    pins `proxy.request.received` and `custom.run.error` so a broken regex
    cannot pass vacuously.
- Follow-up registration: extending the scan found **nine `custom.*` event
  types** persisted by `append_event` but missing from both the catalog and the
  schema (`custom.observation.deadline_exceeded`,
  `custom.provider.effect.unknown`, `custom.response.lost`,
  `custom.run.cancel.observed`, `custom.run.error`,
  `custom.run.result_reconciled`, `custom.run.timeout`,
  `custom.run.unsupported_fault_plan`,
  `custom.worker.crash_after_backend_success`). They are now catalogued and in
  the schema enum (sorted), so emitted and persisted vocabulary match.
- Attribute enums: a parametrized test also scans literal `source_component`,
  `link_method`, `confidence` and `attempt_origin` values in services and
  asserts each is in the schema enum.

## Verification

| Check | Result |
|---|---|
| `uv run pytest tests/unit/test_event_vocabulary.py -q` | 2 passed in 0.20 s |
| ruff / format / mypy | exit 0 |
| Current emitted types vs vocabulary | no unknown types |

## Limits

- Only literal `emit("…")` calls are scanned; event types passed through
  variables (for example some worker events) are not statically resolved.
- `append_event(event_type=…)` literals are not scanned; the validator already
  checks the catalog/schema pair.
- The guard runs in the unit lane and in CI; it does not start services.
