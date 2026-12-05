# P0 Batch 6 — replay integrity, source snapshot sealing, LLM replay restore and bounds

Date: 2026-12-06. Branch: `feat/p0-batch6-replay-integrity`.
These are executor results from this checkout; no independent supervisor re-run
is attached, so no gate status changes.

## 1. Replay manifest v2 seals the persisted snapshot

`services/api/replay_manifest.py` now records `snapshot_sha256` in the manifest:
a canonical SHA-256 over every sibling field of the replay `config_snapshot`
except `replay_manifest` itself. `manifest_sha256` covers the manifest body
including `snapshot_sha256`.

- `GET /api/v1/runs/{id}` calls `verify_replay_snapshot`: it verifies the
  manifest digest and then the sealed snapshot body. Editing `sandbox`,
  `target_ref`, `scenario_hash` or any other sibling field now fails closed
  with 500 `replay manifest integrity check failed`.
- `isolation` is appended after the replay run database is created. The route
  reseals the snapshot with `seal_replay_snapshot` before persisting it, so the
  added operational metadata is covered too.
- Manifests created before this schema version (v1) have no `snapshot_sha256`.
  `verify_replay_snapshot` still verifies their manifest body and accepts them;
  their sibling snapshot fields were never sealed and remain outside the check.
  This is a documented compatibility limit, not a claim of full coverage.
- The manifest's `source.config_sha256` continues to record the source run
  snapshot. Normal (non-replay) source snapshots are not themselves sealed; a
  future replay trusts the source snapshot and records its hash.

## 2. Replay now restores initial state and expected contract from the snapshot

Run creation writes `initial_state` and `expected_contract` into
`config_snapshot`. Replay reads both from the source snapshot and carries them
into the replay snapshot and manifest.

- New-style source snapshots: both fields are restored; the manifest lists
  `initial_state` and `expected_contract` in `restored`.
- Legacy source snapshots that predate the fields: replay falls back to the
  current scenario document (still guarded by the strict `scenario_hash`
  equality) and records the fallback in a new `fallbacks` manifest field.
- A malformed `initial_state` or `expected_contract` in the snapshot returns
  409 `source run snapshot has invalid field types`.

## 3. LLM base URL credentials are rejected

`services/agent/llm.py` now rejects an `ASL_LLM_BASE_URL` that contains
userinfo (`https://user:pass@host`), a query string or a fragment. A path is
still allowed (gateway prefixes are supported). This prevents credentials in
the URL from being stored in `config_snapshot`, exposed by `GET /runs/{id}`, or
copied into the replay manifest. Validation returns
`llm_config_invalid_base_url`.

## 4. Scenario and replay seeds are bounded to the JCS safe integer domain

The scenario content hash uses RFC 8785 canonical JSON. That serializer rejects
integers outside the IEEE-754 safe range: creating a scenario with
`seed = 2**63 - 1` raised `IntegerDomainError` and returned 500. The actual
upper bound is therefore `2**53 - 1`, not the BIGINT column maximum.

- `ScenarioCreate.seed`, `FaultDryRunCreate.seed` and `ReplayCreate.seed` now
  use `MAX_JCS_SEED = 2**53 - 1`.
- `modified_seed` without an explicit seed uses `source_seed + 1`; if the
  source seed is already the maximum, the route returns 422 with
  `source seed is at the maximum; supply an explicit seed` instead of
  overflowing.
- `docs/04_api/openapi.yaml` and `docs/04_api/scenario.schema.json` record the
  same maximum.

## 5. Tamper and self-containment integration tests

`tests/integration/test_run_executor_faults.py` now covers:

- tampering with the manifest body (`replay.seed`) → GET returns 500;
- tampering with a sibling snapshot field (`sandbox`) → GET returns 500;
- a source seed at the JCS maximum: default `modified_seed` returns 422, while
  an explicit seed is accepted;
- replay snapshots are sealed on the normal (no isolation) path and verify
  through `verify_replay_snapshot`;
- a new-style source snapshot restores `initial_state`/`expected_contract` from
  `config_snapshot`; a legacy snapshot falls back to the scenario and records
  `fallbacks`; a snapshot-carried `initial_state` wins over the scenario.

`tests/unit/test_replay_manifest.py` covers sealing, sibling tamper detection,
resealing after appended metadata, and the legacy v1 acceptance path.

## 6. LLM replay restores behavior from the snapshot (Q5)

Replay no longer calls `LLMConfig.from_env()` and compares the result with the
source. `LLMConfig.from_recorded` rebuilds the behavior configuration from the
source snapshot:

- model, `max_tokens`, timeout, input/output pricing and cost budget come from
  the snapshot, so a model rename or vendor price change does not block replay;
- only `ANTHROPIC_API_KEY` comes from the environment (plus the endpoint);
- provider, prompt version and tool-schema SHA-256 remain strict code identity
  and return 409 when they changed;
- the recorded base URL is revalidated with the same credential/transport
  policy and must equal the currently configured `ASL_LLM_BASE_URL`. A
  different endpoint returns 409 instead of sending the server key there; this
  matters because normal run source snapshots are not sealed yet;
- a missing key returns 422 `LLM agent adapter is not configured`; malformed
  or missing snapshot fields return 409.

The API passes the rebuilt config through `_run_job` into
`execute_llm_refund`; the worker uses it instead of rebuilding from the
environment. Normal run creation also hands the worker the exact config used
to build the snapshot, removing the create/worker environment race. The config
and its API key are never written to the snapshot or manifest.

Tests: `tests/unit/test_replay_llm_restore.py` covers behavior restore without
model/budget environment, budget override/fallback, endpoint pinning, URL
policy, code-identity drift and invalid parameters;
`tests/unit/test_llm_runner.py` covers the explicit-config worker path;
`tests/integration/test_llm_api.py` covers a full replay whose environment
model/pricing changed, endpoint mismatch (409) and missing key (422), using an
injected runner with no paid provider call.

## 7. Normal run source snapshots are sealed (Q1 residual)

A normal (non-replay) run now stores its `config_snapshot` with
`snapshot_seal` schema version 1: a canonical SHA-256 over every other field.

- Run creation seals before insert. When run database isolation appends
  `isolation` afterwards, the snapshot is resealed before
  `update_run_config_snapshot`, so isolated runs verify too.
- `GET /runs/{id}` calls `verify_snapshot_integrity` whenever the snapshot is
  a dict. It verifies a replay manifest for replay runs and `snapshot_seal` for
  normal runs, and returns 500 `run config snapshot integrity check failed` on
  mismatch. Legacy snapshots with neither seal are returned unchanged.
- Replay verifies the source snapshot before restoring it and returns 409
  `source run snapshot integrity check failed` on mismatch. The replay manifest
  records `source.sealed: true` only after a full body seal verified. Legacy
  unsealed sources remain replayable and are recorded as `sealed: false`.
- Replay-of-replay sources are verified through their replay manifest: a v2
  manifest reports sealed, a legacy v1 manifest verifies its body digest only
  and reports unsealed.
- A snapshot carrying both a replay manifest and `snapshot_seal` is rejected as
  ambiguous. Replay snapshots are sealed by their manifest only.

Tests: `tests/unit/test_replay_manifest.py` covers sealing, tamper detection,
resealing after appended metadata, malformed seals, both-seal rejection and
legacy/replay seal reporting; `tests/integration/test_run_executor_faults.py`
covers a sealed source marked `source.sealed: true`, a tampered normal source
rejected by GET (500) and replay (409), and a legacy unsealed source replaying
with `source.sealed: false`.

## 8. Seed bounds are enforced at the database layer (3.5)

Migration `0008_seed_jcs_bound` adds `ck_scenarios_seed_jcs` and
`ck_runs_seed_jcs` to `control.scenarios` and `control.runs`:
`CHECK (seed >= 0 AND seed <= 9007199254740991)`. `database/schema.sql`
declares the same named constraints, and `docs/03_architecture/data_model.md`
records the bound.

- The migration preflight raises a clear exception if legacy rows are outside
  the range; it does not rewrite recorded seeds, because changing a seed would
  change the experiment it identifies.
- The revision drops the old auto-named `<table>_seed_check` and any existing
  named constraint, then adds the new one. That makes it safe both on a fresh
  database (0001 executes the current `schema.sql`) and on an upgrade from
  0007. Downgrade restores the original `seed >= 0` constraint.
- `test_database_rejects_seeds_above_the_jcs_safe_maximum` inserts a scenario
  copy with `2**53` (CheckViolation), inserts one at `2**53 - 1`, updates a run
  to `2**53` (CheckViolation), then accepts `2**53 - 1`.
- A rolled-back simulation (`.scratch/batch6/verify_seed_migration.py`, raw log
  `_GATE_EVIDENCE/raw/batch6_seed_migration_preflight.txt`) confirmed the
  preflight raises on legacy out-of-range data and that the rollback leaves the
  new constraint in place. A real `downgrade 0007_producer_evidence` followed by
  `upgrade head` also succeeded and restored the named constraints (raw log
  `_GATE_EVIDENCE/raw/batch6_seed_migration_roundtrip.txt`).

## Verification

```text
pytest -q → 361 passed in 355.78s (4 warnings)
focused unit files → 77 passed
replay/LLM/isolation/Gate 5 integration subset → 31 passed
ruff check . → All checks passed
ruff format --check . → 188 files already formatted
mypy services tests packages → Success: no issues found in 103 source files
secret_scan.py → 459 tracked files, no high-confidence patterns
supply_chain.py --check → snapshot is current
docker compose -f infra/compose.dev.yml config --quiet → exit 0
validate_specs.py → ALL STATIC SPECIFICATION CHECKS PASSED
validate_specs.py --check-manifest → ALL STATIC SPECIFICATION CHECKS PASSED (458 files)
```

One earlier full run of the same change set failed only
`test_s005_sse_close_before_commit_cancels_the_provider_job` with
`component cancellation evidence failed`; the test passed alone and the full
rerun passed. The SSE cancellation evidence path is timing-sensitive; the seed
constraint tests passed in both runs.

An earlier full run also surfaced a pre-existing
`PytestUnhandledThreadExceptionWarning` from `test_run_db_retention.py`: the
payment simulator's durable-commit timer for a run database that the retention
test had just dropped logged `database "asl_run_…" does not exist`. The test
still passed; the final run above has only the four FastAPI deprecation
warnings.

## Honest limits / still open

- A recorded non-default LLM endpoint must be configured as
  `ASL_LLM_BASE_URL` at replay time; the snapshot alone cannot redirect the
  API key. Legacy LLM snapshots without `base_url` or `parameters` fail closed.
- Legacy source snapshots that lack `initial_state`/`expected_contract` still
  fall back to the current scenario document; the strict `scenario_hash` check
  keeps that faithful, and the manifest records the fallback. Source runs are
  still foreign-keyed to their scenario, so replay of a deleted scenario is not
  supported.
- Replay-of-replay chaining and cross-`environment_profile` `target_override`
  semantics are not defined or tested (Q9/Q10).
- Normal run seals are tamper-evident, not tamper-proof. The digest is
  unkeyed: an actor with database write access can edit the snapshot and
  recompute `snapshot_seal` or the replay manifest digests, or delete the seal
  so the run is treated as legacy (`source.sealed: false`). A removed or
  recomputed seal cannot be distinguished from a genuinely old run without an
  external provenance anchor.
- Legacy v1 replay manifests are accepted with manifest-level integrity only.
- Gate 0 remains `UNVERIFIED` and Gates 1–7 `PARTIAL`; no supervisor artifact
  was attached.

Raw logs: `_GATE_EVIDENCE/raw/batch6_*.txt`; Q5 verification logs are
`_GATE_EVIDENCE/raw/batch6_q5_*.txt`; source-seal logs are
`_GATE_EVIDENCE/raw/batch6_source_seal_*.txt`; seed-bound logs are
`_GATE_EVIDENCE/raw/batch6_seed_*.txt`.
