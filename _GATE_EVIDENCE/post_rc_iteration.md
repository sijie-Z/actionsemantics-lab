# Post-RC iteration evidence — 2026-12-03

**Base:** `develop` `a74c148` (v0.1.0-rc.1)
**Integration branch:** `feature/post-rc-iteration`
**Scope:** worker crash/restart recovery, real-stack Playwright CI, CodeQL JS/TS.

This is iteration evidence after the RC tag. It does not change the RC release;
the final v0.1.0 remains deferred.

## 1. Worker crash/restart recovery

Commit: `056ff9d feat(worker): recover orphaned runs after restart`

Implementation:

- `RunStore.recover_orphaned_runs()` scans `QUEUED`, `PREPARING`, `RUNNING` and
  `FINALIZING` runs whose `COALESCE(started_at, created_at)` is older than
  `ASL_RUN_STALE_SECONDS` (default 300).
- For each orphan, one transaction (`FOR UPDATE SKIP LOCKED`) bumps
  `last_sequence`, appends a `run.recovered` event with
  `confidence=UNKNOWN` and attributes `reason=worker_restart`,
  `previous_state`, `stale_after_seconds`, then writes `state=ERROR`,
  `result=UNKNOWN`, `finished_at=now()`.
- No evidence rows are deleted or updated; terminal runs are never selected, so
  repeated sweeps are no-ops.
- `build_app()` runs recovery at startup through a lifespan hook, guarded by
  `ASL_RECOVER_ORPHANED_RUNS` (default true). A missing/unreachable database is
  logged and does not block startup.
- `CANCEL_REQUESTED` is deliberately excluded because it carries an explicit
  cancellation intent.

Observed:

```text
uv run pytest tests/integration/test_worker_recovery.py -q
4 passed in 1.49s

uv run pytest tests/integration -q
36 passed in 21.68s      # agent run

uv run pytest tests/unit -q
15 passed in 1.02s       # agent run

uv run ruff check .
All checks passed!
```

The startup-with-unreachable-DB probe logged
`orphaned-run recovery skipped: connection timeout expired` and the process
started normally.

## 2. Real-stack Playwright CI

Commit: `37bbc40 ci: run real-stack browser check`

- `apps/web/tests/real-stack-check.mjs` now resolves Chromium cross-platform:
  explicit `PLAYWRIGHT_CHROMIUM` / `CHROME_PATH`, Linux `/usr/bin/google-chrome*`
  and `/usr/bin/chromium*`, `which` fallbacks, and the original Windows
  `LOCALAPPDATA/ms-playwright` lookup.
- New `real-stack` GitHub Actions job: installs pnpm/Node, starts
  `infra/compose.dev.yml` with `--wait`, runs the browser check at
  `http://127.0.0.1:3000`, uploads the screenshot artifact, dumps Compose logs
  on failure and always tears the stack down with `down -v`.

Local execution against the already-running Compose stack:

```text
real-stack-check: PASS
run: http://127.0.0.1:3000/runs/e715ed56-6e77-4f2f-8436-f67bbea427c8
screenshot: _GATE_EVIDENCE/raw/ui-real-stack-postrc.png
```

GitHub Actions execution of the new job is pending; this evidence only proves
the local browser check and workflow syntax/config.

## 3. CodeQL JavaScript/TypeScript

Commit: `f7a4da1` (worktree branch; cherry-picked as `c448e88`)

- New `.github/workflows/codeql.yml` (`codeql-js`) analyzes
  `javascript-typescript` with `build-mode: none` on push/PR to `develop`/`main`
  and a weekly schedule.
- Permissions: `security-events: write`, `actions: read`, `contents: read`,
  `packages: read`.
- No Python/actions analysis is duplicated; default setup still owns
  `actions`/`python`, and adding JS/TS here avoids language overlap.

Validation: YAML parsed and structural assertions passed; `actionlint` was not
installed; GitHub Actions not executed locally.

## 4. CI status

- The new `real-stack` job is additive and not yet a required branch-protection
  context.
- Required checks remain the existing 8 until the first GitHub run of the new
  job is green.
- CodeQL JS/TS must be verified on GitHub after merge; if GitHub reports a
  conflict with default setup, disable JS/TS default setup rather than adding
  overlapping languages.

## 5. Limitations

- Recovery marks orphaned runs ERROR/UNKNOWN; it does **not** auto-retry the
  action, because blind retry could create duplicate effects. Manual replay is
  the safe path.
- Recovery runs at startup only, not as a periodic sweep.
- The real-stack job is heavier than the other CI jobs and may need a longer
  timeout on slower runners.
- CodeQL JS/TS coverage depends on GitHub's CodeQL runner and is not verified by
  this local evidence.
