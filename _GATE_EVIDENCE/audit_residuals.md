# Issue #33 audit residuals — M9 / M10 / M11 / M12 / H4 / H5

**Date:** 2026-12-08
**Branch:** `fix/audit-residuals` (base `develop` `21f3712`)
**Scope:** the issue #33 residual items selected for this batch after re-checking
the issue's checklist against the current tree. This is not a new Gate: the gate
matrix is unchanged and Gates 0–7 remain `PASS`/`SUPERVISOR_REVIEWED`.

## Item matrix

| Item | State before this batch | Result | Evidence |
|---|---|---|---|
| M9 static demo / lane parity | Demo page mapped sources locally; the test mapped `client` to the MCP lane while the page and API map it to Agent; unknown producers were dropped instead of falling into Backend. | **FIXED** | Shared `apps/web/lib/lanes.ts` mirrors `services/api/app.py`'s timeline partition; `apps/web/tests/lanes.test.ts` and `demo-data.test.ts` lock the canonical mapping and unknown→backend; browser check counts 3 lanes and all 14 demo events. |
| M10 browser check dead in CI | `browser-check.mjs` existed but required an externally started mock API + Next server; the `node` job never ran it. | **FIXED** | The check now self-hosts the mock Control API and `next start` on free loopback ports (external `UI_BASE_URL` still supported), and `.github/workflows/ci.yml` runs it in the `node` job with `PLAYWRIGHT_CHROMIUM=/usr/bin/google-chrome`. |
| H5 deterministic UNKNOWN fixture | UNKNOWN fixture and token-leak assertions existed but ran only locally. | **VERIFIED + CI-ENFORCED** | Same browser check asserts the UNKNOWN headline, IN_FLIGHT-only Oracle text, three lanes, and no PASS/FAIL/COMMITTED promotion on every PR. |
| Browser/error e2e depth | No browser-level negative-auth, wrong-token, or upstream-error checks. | **FIXED** | Added anonymous redirect to `/login`, wrong-bootstrap error, and simulated upstream 500 (`dddddddd-…`) rendering an alert with no PASS badge. |
| M11 Compose env names | Fixed in audit batch 1 (#34). | **VERIFIED CLOSED** | `.env.example` and `infra/compose.dev.yml` both use `ASL_ALLOWED_ORIGINS` / `ASL_ALLOWED_HOSTS`; compose defaults match the example values. |
| M12 ESLint / jsx-a11y | Fixed in audit batch UI/DNS (#42–#43). | **VERIFIED CLOSED** | Root `lint` script is `prettier --check . && eslint apps/web`; CI `node` job runs `pnpm lint` before build. |
| H4 replay/contract consistency | Fixed in batch 3 (#41): `field_equals` identity invariants are rewritten to the replay sandbox before evaluation. | **VERIFIED CLOSED** | `services/api/reporting.py::_scope_contract_for_run`; `tests/integration/test_gate5.py` replays a run and asserts the replay report result is `PASS` (lines 290–293). |
| UI error accessibility (found while verifying) | The "run failed to load" branch rendered plain muted text with no alert role. | **FIXED** | `apps/web/app/runs/[id]/page.tsx` early-return error now uses `class="error" role="alert"`. |

## Commands and results

| Command | Exit | Result |
|---|---|---|
| `pnpm lint` | 0 | Prettier clean; ESLint + jsx-a11y clean |
| `pnpm --filter @asl/web test` | 0 | 23 tests passed (includes new lane-parity tests) |
| `pnpm --filter @asl/web build` | 0 | Next production build |
| `pnpm --filter @asl/web browser-check` | 0 | Anonymous redirect, wrong-token error, PASS run, UNKNOWN run, upstream error, demo parity, no token leakage |
| `uv run pytest -q` | 0 | 455 passed, 5 warnings in 699.83 s |
| `uv run ruff check .` / `ruff format --check .` | 0 | All checks passed / formatted |
| `uv run mypy services tests packages` | 0 | Success: no issues found |

Browser-check output (2026-12-08, local Windows, Playwright Chromium):

```json
{
  "anonymous_redirect": "http://127.0.0.1:<port>/login",
  "wrong_bootstrap_error": "invalid bootstrap token",
  "run_error_displayed": "simulated control API failure",
  "localStorage_keys": [],
  "sessionStorage_keys": [],
  "control_token_in_html": false
}
```

Screenshots refreshed under `_GATE_EVIDENCE/raw/`: `ui-login.png`,
`ui-login-error.png`, `ui-dashboard.png`, `ui-run.png`, `ui-run-unknown.png`,
`ui-run-error.png`, `ui-demo.png`.

## Verification of the previously fixed items

- **M11:** `.env.example` lines 51–52 define `ASL_ALLOWED_ORIGINS` and
  `ASL_ALLOWED_HOSTS`; `infra/compose.dev.yml` lines 206–207 consume the same
  names with matching defaults. No rename or drift found.
- **M12:** `package.json` root `lint` = `prettier --check . && eslint apps/web`;
  `pnpm lint` exits 0. `ci.yml` `node` job runs it.
- **H4:** replay identity invariants are scoped by
  `_scope_contract_for_run` using `config_snapshot.sandbox`; `test_gate5` asserts
  the replay report result is `PASS` rather than the stale sandbox identity
  causing a FAIL.

## Residuals still open (not claimed fixed)

- Event/timeline UI is still capped at 1000 rows with client-side "raise the
  cap" slicing; no cursor pagination from the UI.
- Per-route titles, route announcer, skip link, full keyboard/a11y pass, theme
  contrast and stacked-table layouts remain incomplete.
- Workspace probe/create requests can still race a project switch.
- Standalone Compose proxy has no per-run evidence channel and buffers
  responses; managed HA/failure domain is absent.
- `control.runs.error_code` is selected and displayed but not yet populated by
  the worker finalization paths.
- No paid LLM call in CI; the real-stack smoke does not drive S-005/S-006 SSE
  close scenarios end to end.

## Limitations

- The browser check runs against the mock Control API, not the Compose stack;
  the `real-stack` job remains the live-topology gate.
- The demo lane parity is asserted in TypeScript and end-to-end rendering; the
  Python timeline partition remains the authoritative implementation and is
  covered by its own API tests.
- Screenshots are point-in-time local artifacts; the assertions, not the images,
  are the pass criteria.
