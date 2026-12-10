# Event vocabulary drift guard

**Date:** 2026-12-10
**Branch:** `feat/event-vocabulary-guard` (base `develop`)
**Scope:** prevent a repeat of the reviewer-caught defect where
`proxy.request.rejected` was emitted and persisted but missing from the event
catalog and schema. Gates 0–7 remain `PASS`/`SUPERVISOR_REVIEWED`.

## What changed

- `tests/unit/test_event_vocabulary.py` (new, 2 tests):
  - parses the event catalog table and the `event.schema.json` enum and asserts
    they agree (47 types);
  - scans every `services/**/*.py` for literal `emit("<type>", …)` calls and
    asserts each type is in both the catalog and the schema. Today 17 literal
    types are emitted; the test also pins `proxy.request.received` so a broken
    regex cannot pass vacuously.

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
