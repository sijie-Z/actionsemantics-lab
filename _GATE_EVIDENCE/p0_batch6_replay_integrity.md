# P0 Batch 6 — replay snapshot sealing, base URL and seed bounds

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

## 2. LLM base URL credentials are rejected

`services/agent/llm.py` now rejects an `ASL_LLM_BASE_URL` that contains
userinfo (`https://user:pass@host`), a query string or a fragment. A path is
still allowed (gateway prefixes are supported). This prevents credentials in
the URL from being stored in `config_snapshot`, exposed by `GET /runs/{id}`, or
copied into the replay manifest. Validation returns
`llm_config_invalid_base_url`.

## 3. Scenario and replay seeds are bounded to the JCS safe integer domain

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

## 4. Tamper integration tests

`tests/integration/test_run_executor_faults.py` now covers:

- tampering with the manifest body (`replay.seed`) → GET returns 500;
- tampering with a sibling snapshot field (`sandbox`) → GET returns 500;
- a source seed at the JCS maximum: default `modified_seed` returns 422, while
  an explicit seed is accepted;
- replay snapshots are sealed on the normal (no isolation) path and verify
  through `verify_replay_snapshot`.

`tests/unit/test_replay_manifest.py` covers sealing, sibling tamper detection,
resealing after appended metadata, and the legacy v1 acceptance path.

## Verification

```text
pytest -q → 323 passed in 366.85s (5 warnings)
focused unit files → 42 passed
replay integration subset → 9 passed
ruff check . → All checks passed
ruff format --check . → 186 files already formatted
mypy services tests packages → Success: no issues found in 103 source files
secret_scan.py → 415 tracked files, no high-confidence patterns
supply_chain.py --check → snapshot is current
docker compose -f infra/compose.dev.yml config --quiet → exit 0
validate_specs.py → ALL STATIC SPECIFICATION CHECKS PASSED
validate_specs.py --check-manifest → ALL STATIC SPECIFICATION CHECKS PASSED (423 files)
```

The 5th warning is a pre-existing `PytestUnhandledThreadExceptionWarning` from
`test_run_db_retention.py`: the payment simulator's durable-commit timer for a
run database that the retention test has just dropped logs
`database "asl_run_…" does not exist`. It does not fail the test and is a test
teardown race, not a Batch 6 regression.

## Honest limits / still open

- LLM replay still requires `LLMConfig.from_env()` to match the source model,
  base URL, pricing, timeout and token limit; the source snapshot alone is not
  sufficient (Q5).
- `initial_state` and `expected_contract` are still read from the current
  scenario document; the `scenario_hash` check keeps them faithful while the
  scenario exists, but replay is not fully self-contained and a deleted
  scenario returns 404 (Q6).
- Replay-of-replay chaining and cross-`environment_profile` `target_override`
  semantics are not defined or tested (Q9/Q10).
- Normal run snapshots are not sealed; only replay snapshots carry the v2
  seal (Q1 residual).
- Legacy v1 replay manifests are accepted with manifest-level integrity only.
- Gate 0 remains `UNVERIFIED` and Gates 1–7 `PARTIAL`; no supervisor artifact
  was attached.

Raw logs: `_GATE_EVIDENCE/raw/batch6_*.txt`.
