# Testing strategy and CI/CD pipeline

**Status:** adopted 2026-12-10. Applies to every change after Gate 7.

## 1. Test-first loop (TDD)

New behavior starts with a failing test, then the implementation, then a
refactor pass while green:

1. **Red** — write or extend the smallest test that expresses the contract
   (a unit test for pure logic, a protocol test for MCP/SSE behavior, an
   integration test for DB/worker/recovery paths). Run it alone and confirm it
   fails for the intended reason.
2. **Green** — implement until that test and the nearby suite pass.
3. **Refactor** — simplify; rerun the same tests; no behavior change.

Bug fixes must include a regression test that fails before the fix. Evidence
docs record the failing-then-passing command when a fix is non-trivial.

## 2. Test pyramid and markers

| Marker | Scope | Runtime | Command |
|---|---|---|---|
| `unit` | pure functions, validators, schemas | seconds | `uv run pytest -m unit -q` |
| `protocol` | MCP transport, proxy, SSE, headers | < 1 min | `uv run pytest -m protocol -q` |
| `integration` | PostgreSQL, worker, recovery, Compose-adjacent | minutes | `uv run pytest -m integration -q` |
| (web) | React units | seconds | `pnpm --filter @asl/web test` |
| (e2e) | mock browser + Compose real stack | minutes | `pnpm --filter @asl/web browser-check` / `real-stack-check` |

The full suite (`uv run pytest -q`) is the merge gate. The integration suite
truncates shared schemas, so **suites run exclusively** — never start a second
pytest process on the host database. Use `--basetemp=.scratch/pytest/<run-id>`
and keep all scratch files inside the project.

## 3. CI/CD pipeline

GitHub Actions (`.github/workflows/ci.yml`) is the pipeline — a Jenkins server
is not part of this environment. Required jobs on every PR:

1. `lint` — ruff check + format.
2. `typecheck` — mypy.
3. `test` — unit + protocol, no database.
4. `integration` — full pytest suite against PostgreSQL 17.6, including the
   branch-aware coverage gate (`pytest-cov`, `--cov-branch`,
   `--cov-fail-under=82`; measured 84%: 5627 statements, 1866 branches);
   coverage XML is uploaded as an artifact.
5. `contract` — `validate_specs.py` manifest/commits/specs.
6. `supply-chain` — secret scan + supply-chain snapshot.
7. `node` — web unit tests, build, typecheck.
8. `real-stack` — Compose two-instance topology, browser check and the
   Playwright real-stack run (7 runs including UI-driven S-005/S-006).
9. `CodeQL` — static analysis.

Merge criteria: all required checks green, no unresolved review threads, and
the independent supervisor review PASS recorded in `_GATE_EVIDENCE/`. CI is
authoritative for pass/fail; review adds coverage, not a substitute.

## 4. Bots

- **CodeRabbit** (`.coderabbit.yaml`): automatic review on PRs targeting
  `main`/`develop`, high-level summary, evidence artifacts excluded.
- **Dependabot** (`.github/dependabot.yml`): weekly grouped updates for pip,
  npm, GitHub Actions and Docker.
- **CodeQL** (`.github/workflows/codeql.yml`): python and
  javascript-typescript on push/PR.

## 5. Flake policy

A flaky test is a defect. When a suite fails under load but passes in
isolation, record both runs, the load, and the isolated command in the
evidence; do not add retries that mask the failure. Timing-sensitive tests get
bounded waits or load-tolerant deadlines rather than sleeps.

## 6. Local hooks

`.pre-commit-config.yaml` mirrors the cheap CI lanes so the TDD loop stays fast:

```
uvx pre-commit install          # once per clone
uvx pre-commit run --all-files  # ruff check/format, secret scan, prettier
```

The hooks are local (`language: system`) and use the repository's own `uv` and
`pnpm` environments; they add no new supply-chain surface.

## 7. Evidence

Every batch links its test commands and results in `_GATE_EVIDENCE/`, with
reviewer artifact hashes when independently reviewed. `MANIFEST.sha256` is
regenerated in a normal checkout (never a linked worktree without the walker
fix) and validated with `--check-manifest`.
