# Verdict version history in the run detail

**Date:** 2026-12-10
**Branch:** `feat/verdict-history` (base `develop` `1ec2bb9`)
**Scope:** close the gap that the UI showed only the latest verdict projection;
the append-only `control.run_verdicts` versions are now visible. Gates 0–7
remain `PASS`/`SUPERVISOR_REVIEWED`.

## What changed

- `services/api/repository.py`: `list_verdicts(run_id)` returns versions ordered
  by `version` with `verdict_id`, status, reason, oracle snapshot id, event
  watermark, contract hash, issued time and supersedes id.
- `services/api/app.py`: `GET /api/v1/runs/{run_id}/verdicts` (bearer auth,
  404 unknown run); OpenAPI documents it (23 paths).
- `apps/web/lib/allowlist.ts`: the BFF allows the new read.
- `apps/web/app/runs/[id]/page.tsx`: fetches verdicts alongside the report and
  renders a **Verdict history** table (version, status badge, reason, event
  watermark, oracle snapshot id or an em-dash placeholder, issued) in the same
  scrollable region pattern as the other tables.
- `apps/web/tests/mock-api.mjs` / `browser-check.mjs`: the mock run has two
  versions and the check asserts two rows with the latest status PASS.

## Verification

| Check | Result |
|---|---|
| `uv run pytest tests/integration/test_verdict_history.py tests/integration/test_openapi_route_sync.py -q` | 3 passed in 13.21 s |
| `pnpm --filter @asl/web browser-check` | exit 0, verdict history asserted (2 versions, PASS latest, watermark, snapshot placeholder) |
| `pnpm --filter @asl/web test` / build | 27 passed / build exit 0 |
| `uv run pytest -q` | 562 passed, 5 warnings in 996.09 s |
| ruff / format / mypy / validators | exit 0 |

## Limits

- The history is read-only; there is no version diff view or filtering.
- Reason strings are shown verbatim (source-level codes, not a taxonomy).
- No pagination: verdict counts are small by design (append-only finalization).
- The oracle snapshot is shown as an id reference only; the run page does not
  render the snapshot contents for older versions.
- Verdict watermark is displayed as a number; the event list is not filtered to
  that watermark.
