# P0 Batch 7 — replay chain, target provenance and sealed-source enforcement

Date: 2026-12-06. Branch: `feat/replay-chain-provenance`, merged by PR #69
(merge `5c851a2`, feature commit `1f02945`).
These are executor results from this checkout and CI; no independent supervisor
re-run is attached, so no gate status changes.

## 1. Replay-of-replay records its chain

- Replay snapshots now carry `replay_chain`:
  `{"root_run_id": "<source run>", "depth": 1}` for a replay of a normal run.
- Replaying a replay continues the chain (`depth + 1`, same root).
  `REPLAY_CHAIN_MAX_DEPTH = 3`; a further replay returns 409
  `replay chain depth limit exceeded`.
- Malformed chain metadata (non-object, empty/non-string root, non-integer or
  boolean depth, depth < 1) returns 409 `source run has an invalid replay chain`.
- The replay manifest records the same object under `chain`.
- Replay snapshots created before this batch have no chain metadata and start a
  new chain at depth 1; their true history cannot be reconstructed.

## 2. Target identity and environment changes are recorded

- Normal run creation writes `target_environment_profile` into
  `config_snapshot` (covered by `snapshot_seal`).
- Replay manifests record a `target` object with `overridden`, `source_ref`,
  `source_environment_profile`, `resolved_ref`, `resolved_environment_profile`
  and `environment_changed`.
- `environment_changed` is true only for a target override whose resolved
  profile differs from the source profile. If the source snapshot predates the
  profile field, the profile is read from the current target record; an
  unreadable target yields `UNKNOWN` and an override is reported as changed.
- Replay snapshots record the resolved `target_environment_profile`.

## 3. Legacy unsealed sources and strict mode

- Replay manifests add a top-level `snapshot_sealed` flag mirroring
  `source.sealed` (true only after a full body seal verified).
- Legacy unsealed sources remain replayable by default and are marked
  `snapshot_sealed: false`.
- `ASL_REQUIRE_SEALED_REPLAY=1` makes the replay route return 409
  `source run snapshot is not sealed; strict replay is enabled` before any run
  is created. Sealed sources are still accepted in strict mode. The switch is
  documented in `.env.example`.

## Tests added

- Unit (`tests/unit/test_replay_manifest.py`): manifest `chain`/`target`/
  `snapshot_sealed` recording; chain start, continuation and depth cap;
  malformed chain metadata.
- Integration (`tests/integration/test_run_executor_faults.py`):
  replay-of-replay reaching depth 2 with the original root; depth-limit and
  malformed metadata 409s; environment-change recording for a cross-profile
  override and `environment_changed: false` for a same-profile override;
  strict mode rejecting an unsealed source, accepting the same source with the
  switch off, and accepting a sealed source with the switch on.

## Verification

```text
uv run ruff check services/api/replay_manifest.py services/api/app.py \
  tests/unit/test_replay_manifest.py tests/integration/test_run_executor_faults.py
  → All checks passed
uv run ruff format --check (same files) → 4 files already formatted
uv run mypy services tests packages → no issues in 104 source files
uv run pytest -q tests/unit/test_replay_manifest.py → 30 passed
uv run pytest -q -m unit → 169 passed
uv run pytest -q tests/integration/test_run_executor_faults.py -k replay
  → 16 passed (includes the four new tests)
python scripts/validate_specs.py --check-manifest
  → ALL STATIC SPECIFICATION CHECKS PASSED
python scripts/validate_specs.py --check-commits
  → ALL STATIC SPECIFICATION CHECKS PASSED
```

CI (GitHub Actions, PR #69 head `1f02945`):

- `integration` pass in 2m29s (run 47631689940, job 146025472385)
- `real-stack` pass in 1m54s (run 47631689940, job 146025472655)
- All nine required checks green; merge `5c851a2`.

One earlier local run of the replay subset (before a clean rerun) failed
`test_replay_uses_the_source_snapshot_not_the_current_scenario` and
`test_replay_preserves_a_seed_larger_than_32_bits` under load; both passed
standalone, together, and in the clean 16-test rerun above, and the same suite
passed in CI. No code on those paths changed in this batch.

## Honest limits / still open

- Legacy replay snapshots restart the chain at depth 1; depth metadata cannot
  be backfilled truthfully.
- `environment_changed` is conservative: an override from an `UNKNOWN` source
  profile is reported as changed.
- The strict switch is opt-in and does not re-seal or migrate existing runs.
  Seals remain tamper-evident, not tamper-proof (ADR-006).
- Gate 0 remains `UNVERIFIED` and Gates 1–7 remain `PARTIAL`; no supervisor
  re-run artifact is attached to this batch.
