# ASL-0801 — CI / workflow delivery evidence

**Branch commit:** post-RC iteration (see `_GATE_EVIDENCE/post_rc_iteration.md`)
**Date:** 2026-12-03
**Scope:** delivery infrastructure, not product behavior.

## Local CI run

Command:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/ci.ps1
```

Observed (last run):

```text
== ruff check ==
All checks passed!
== ruff format ==
72 files already formatted
== mypy ==
Success: no issues found in 41 source files
== unit/protocol ==
21 passed, 23 deselected in 44.30s
== spec validation ==
ALL STATIC SPECIFICATION CHECKS PASSED
== manifest ==
PASS manifest: 204 files
CI checks completed.
```

The first version of the script silently returned 0 after validator import failures; it now uses a checked-step helper and exits nonzero on any failed command. This failure/fix is intentionally recorded rather than hidden.

## Full local CI with integration

Command:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/ci.ps1 -Integration
```

Observed:

```text
== integration ==
23 passed, 21 deselected in 24.19s
CI checks completed.
CI_INTEGRATION_EXIT=0
```

The integration job starts the PostgreSQL 17.6 service, applies Alembic + roles + seed, and runs the full pytest suite (`pytest -q`) so unit, protocol, integration and security-marked tests all execute in one DB-backed lane.

## GitHub Actions

`.github/workflows/ci.yml` now has nine delivery jobs (CI plumbing, not Gate 6
acceptance; Gate 6 is the Security and packaging checklist):

| Job | Content |
|---|---|
| lint | Ruff check + format check |
| typecheck | Mypy over `services tests packages` |
| test | unit + protocol |
| integration | PostgreSQL 17.6 service, Alembic/roles/seed, full `pytest -q` (unit + protocol + integration + security) |
| contract | spec validation + MANIFEST check |
| compose | Compose config validation |
| supply-chain | SBOM/license snapshot check + tracked-file secret scan |
| node | pnpm lint/build/web tests + BFF e2e |
| real-stack | full Compose stack + Playwright browser PASS check (required 9th context) |

Observed on GitHub after release polish. This is a historical snapshot recorded
on 2026-12-04 for PRs through #28; post-RC PRs through #60 are tracked in issue
#33 and checked by the same nine jobs. No per-PR raw CI artifact was retained
for those later runs.

- PR #16: 9/9 required checks green, including `real-stack` (1m54s); CodeQL default setup covers `javascript-typescript`.
- PR #17: 9/9 required checks green for the Reliability Matrix and bilingual README; `real-stack` 1m58s.
- PR #18: 9/9 required checks green for the fault-plan dry-run; `real-stack` 1m33s.
- PR #19: 9/9 required checks green for duplicate/concurrent attempt semantics.
- PR #21: 9/9 required checks green for target discovery metadata (migration + probe UI).
- PR #24: 9/9 required checks green for the generic Oracle adapter and run/order scope.
- PR #25: 9/9 required checks green for the optional real LLM adapter.
- PR #26: 9/9 required checks green for OTel non-identity and legacy compatibility tests.
- PR #27/#28: 9/9 required checks green for wall-clock concurrency and partial-commit crash semantics.
- Tag `v0.1.0-rc.1`: the same CI workflow ran and passed.
- CodeQL default setup: `actions` + `python`, 0 open alerts after the validator
  logging fix.
- Default CodeQL setup already covers `javascript-typescript`; the advanced
  workflow is a disabled manual placeholder to avoid a GitHub configuration conflict.
- The `contract` job checks out full history (`fetch-depth: 0`) and runs
  `validate_specs.py --check-commits`: gate evidence must cite full
  40-character SHAs, and each recorded commit must exist in the local repository.
  A green CI run is `CI_EXECUTED`, not supervisor review.

## Templates

- `.github/ISSUE_TEMPLATE/gate-task.yml`: task ID, Gate, scope, acceptance, tests, risks, evidence.
- `.github/ISSUE_TEMPLATE/bug.yml`: reproduction and Gate.
- `.github/pull_request_template.md`: exact commands/output, security invariants, limitations, rollback.
- `.github/ISSUE_TEMPLATE/config.yml`: blank issues disabled.

## Limitations

- `real-stack` is now a required branch-protection context; it runs a full Compose build and may be the long pole.
- CodeQL JS/TS is verified through GitHub default setup (PR #16 Analyze (javascript-typescript): success).
- Worker recovery marks orphaned runs `ERROR`/`UNKNOWN`; it intentionally does not auto-retry the effect.
- CI job count changed over time: PR #2 has a seven-job raw snapshot
  (`_GATE_EVIDENCE/raw/github_ci.txt`), release-polish runs recorded eight, and
  the current workflow has nine. Job count is delivery evidence, not a Gate 6
  acceptance criterion.
- CI uses test-only local passwords and a synthetic Payment Simulator; no production secrets.

## Gate 6 closure run — 2026-12-07

- PR #81 (`feat/gate6-security-closure` → `develop`), head
  `f651e0f19375e78ca8be2c59b5c6ddb6cdd13cd0`; the branch also contains the
  supervisor-reviewed implementation commit
  `7a09cd22f92b7e3a1c0f3736375ce8d392d418a9`.
- `ci.yml`: all nine jobs passed on both the push-event run `47804800624` and
  the pull-request run `47804811341` — lint, typecheck, test, integration,
  contract, compose, node, supply-chain and real-stack (1m53s on the PR run,
  Playwright artifact uploaded).
- GitHub CodeQL default setup (`actions`, `python`, `javascript-typescript`):
  0 new alerts on the final commit. Earlier clear-text-logging alerts in the
  intentional redaction unit tests and in a committed evidence probe script
  were removed at their source; no code-scanning alert was dismissed.
- The docs commit that records this section re-runs the same nine jobs; that
  run is the pull request's final required-check state.
