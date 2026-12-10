# Branch-aware coverage gate

**Date:** 2026-12-10
**Branch:** `feat/branch-coverage-gate` (base `develop` `44e76f4`)
**Scope:** strengthen the CI coverage gate from line-only to branch-aware.
Gates 0–7 remain `PASS`/`SUPERVISOR_REVIEWED`.

## What changed

- `.github/workflows/ci.yml`: the integration job runs pytest-cov with
  `--cov-branch` and `--cov-fail-under=82` (previously line-only at 84).
- `docs/05_plan/TESTING_STRATEGY.md`: documents the branch-aware gate.

## Measurement

A full suite with `--cov-branch` on the current develop:

- **84%** combined coverage: 5627 statements (739 missed) and 1866 branches
  (337 partial).
- 540 passed; one test
  (`test_normal_run_snapshots_are_sealed_and_tamper_evident`) failed under the
  coverage run and passed alone in 38.75 s — the known load/coverage flake,
  disclosed rather than retried.
- The gate is set to **82%**, two points below the measured value, to allow
  refactors while still failing on real regressions.

## Verification

| Check | Result |
|---|---|
| Coverage measurement | 84% branch-aware (see above) |
| Failed test rerun alone | 1 passed in 38.75 s |
| CI | the PR's own integration job exercises the new gate |
| ruff / format / mypy | exit 0 |

## Limits

- The threshold applies to services+packages combined; a single low module can
  be masked by overall growth.
- pytest-cov reports partial branches; a branch taken only one way still counts
  against the total.
- Flaky timing tests remain a known CI risk (see the open-questions document);
  the gate does not add retries.
