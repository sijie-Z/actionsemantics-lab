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

GitHub Actions execution: PR #16 `real-stack` job passed in 1m54s; the
`codeql-js` workflow's `Analyze (javascript-typescript)` job also passed.

## 3. CodeQL JavaScript/TypeScript

GitHub's **default CodeQL setup** already reports languages
`actions`, `python`, `javascript-typescript` and `typescript`; PR #16's
default-setup run completed successfully with `Analyze (javascript-typescript)`.

An advanced `.github/workflows/codeql.yml` was initially added, but GitHub rejected
its SARIF upload with:

```text
CodeQL analyses from advanced configurations cannot be processed when the
default setup is enabled
```

Therefore the repository keeps default setup as the single CodeQL configuration.
The advanced workflow was converted to a manual no-op placeholder
(`codeql-js-disabled`) so it cannot conflict with default setup; deleting the
placeholder requires separate owner approval. No Python/actions analysis was
moved out of default setup.

## 4. CI status

- `real-stack` is now the 9th required branch-protection context.
- CodeQL JS/TS is covered by GitHub default setup; PR #16 `Analyze (javascript-typescript)` passed. The advanced workflow is a disabled placeholder pending deletion approval.
- If GitHub later adds JS/TS to default setup, disable that language in default
  setup rather than adding overlapping languages.

## 5. Limitations

- Recovery marks orphaned runs ERROR/UNKNOWN; it does **not** auto-retry the
  action, because blind retry could create duplicate effects. Manual replay is
  the safe path.
- Recovery runs at startup only, not as a periodic sweep.
- The real-stack job is heavier than the other CI jobs and may need a longer
  timeout on slower runners.
- CodeQL JS/TS coverage depends on GitHub's CodeQL runner and is not verified by
  this local evidence.
