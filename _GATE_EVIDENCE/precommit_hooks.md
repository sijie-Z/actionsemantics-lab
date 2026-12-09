# Pre-commit hooks for the local TDD loop

**Date:** 2026-12-10
**Branch:** `feat/precommit-hooks` (base `develop` `642372b`)
**Scope:** mirror CI's cheap lanes locally so the red-green-refactor loop fails
fast before pushing. Gates 0–7 remain `PASS`/`SUPERVISOR_REVIEWED`.

## What changed

- `.pre-commit-config.yaml` (new), local `language: system` hooks using the
  repository's own `uv`/`pnpm` environments (no new supply-chain surface):
  `ruff check --fix --force-exclude`, `ruff format --force-exclude`, the
  secret scan, and `prettier --check`. `--force-exclude` makes the ruff hooks
  honour the repository's `scripts/` exclusion; without it, explicit file
  arguments lint excluded files and produce false failures.
- `docs/05_plan/TESTING_STRATEGY.md`: a local-hooks section with
  `uvx pre-commit install` / `run --all-files`.

## Verification

| Check | Result |
|---|---|
| `uvx pre-commit run --all-files` | exit 0; all four hooks pass |
| `uv run ruff check .` / `ruff format --check .` | exit 0 |
| `pnpm exec prettier --check` (hook) | exit 0 |
| secret scan (hook) | passed |

## Limits

- Hooks are opt-in per clone (`pre-commit install`); CI remains the enforcement
  point and does not run pre-commit itself.
- The hooks do not run tests; the fast unit lane remains a manual step and the
  full suite stays in CI.
