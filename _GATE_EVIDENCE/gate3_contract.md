# Gate 3 — Contract correctness evidence

**Status:** PASS (independent supervisor reviewed).
**Reviewed commit:** `18b94f1bdd994792a2bbcccb5146b4ceea62f5e1` — `feat(g3): harden contract invariants and add seed/evaluator coverage`.
**Review window (UTC):** 2026-12-07T02:52:32Z – 2026-12-07T02:57:58Z.
**Environment:** Windows 11, Python 3.12.8 (pytest 9.2.0), uv 0.12.13, PostgreSQL 17.6 portable at `127.0.0.1:55432` (disposable database `actionsemantics`, bootstrap user `asl_bootstrap`, trust auth), `rfc8785` pinned, Pydantic 2.x.
**Historical executor evidence:** `a02b39b9db1101935cd5c052c878d5a85f64c18a` (kept in `raw/gate3_pytest.txt`; superseded by the reviewed commit).

---

## 1. Reproduce

The integration fixtures drop and recreate the `control`, `business` and `provider`
schemas, so they may only target the disposable local cluster. `ASL_RUN_DB_PROFILE`
must be unset or `shared`.

```bash
uv run pytest tests/unit/test_gate3.py -v
uv run pytest tests/integration/test_gate3_contract.py -v
uv run pytest tests/integration/test_gate1.py -v
uv run pytest tests/integration/test_gate7_duplicate.py -v
uv run pytest tests/integration/test_run_executor_faults.py -k "jcs_seed or database_rejects_seeds_above or changed_payload_retry" -v
uv run pytest tests/unit/test_api_validation.py -v
uv run pytest tests/unit/test_gate7_otel_identity_report.py -v
uv run ruff check .
uv run ruff format --check .
uv run mypy services tests
python -I scripts/validate_specs.py
python -I scripts/validate_specs.py --check-manifest
```

---

## 2. Independent supervisor review

An independent fresh-context reviewer worked in an isolated clone
(`--no-hardlinks`, detached checkout of `18b94f1bdd994792a2bbcccb5146b4ceea62f5e1`,
`uv sync --frozen` in a clone-local `.venv`), read-only on tracked files.
`git rev-parse HEAD` equalled the reviewed commit in clone and main checkout, and
`git status --porcelain` was empty before and after. Every command ran once,
sequentially; database tests were never concurrent; exit codes came from
`PIPESTATUS[0]`, not from `tee`.

| # | Command | Exit | Result |
|---|---|---|---|
| 1 | `uv run pytest tests/unit/test_gate3.py -v` | 0 | 14 passed in 1.35s |
| 2 | `uv run pytest tests/integration/test_gate3_contract.py -v` | 0 | 8 passed, 4 warnings in 13.14s |
| 3 | `uv run pytest tests/integration/test_gate1.py -v` | 0 | 13 passed, 4 warnings in 16.15s |
| 4 | `uv run pytest tests/integration/test_gate7_duplicate.py -v` | 0 | 2 passed, 4 warnings in 10.78s |
| 5 | `uv run pytest tests/integration/test_run_executor_faults.py -k "jcs_seed or database_rejects_seeds_above or changed_payload_retry" -v` | 0 | 3 passed, 28 deselected in 19.05s |
| 6 | `uv run pytest tests/unit/test_api_validation.py -v` | 0 | 2 passed in 2.10s |
| 7 | `uv run pytest tests/unit/test_gate7_otel_identity_report.py -v` | 0 | 1 passed in 0.72s |
| 8 | `uv run ruff check .` | 0 | All checks passed |
| 9 | `uv run ruff format --check .` | 0 | 192 files already formatted |
| 10 | `uv run mypy services tests` | 0 | no issues in 99 source files |
| 11 | `python -I scripts/validate_specs.py` | 0 | all static specification checks passed |
| 12 | `python -I scripts/validate_specs.py --check-manifest` | 0 | all checks passed; manifest 519 files |

Total acceptance-relevant tests: 14 + 8 + 13 + 2 + 3 + 2 + 1 = **43 passed**.
No skips, no xfails, no reruns, no observed flake. Reviewer verdict: **PASS**.

Artifact SHA-256 (committed bytes; raw copies under `_GATE_EVIDENCE/raw/`):

| Artifact | SHA-256 |
|---|---|
| `gate3_supervisor_report.txt` | `d492e9945e532b9c73d37e5796b947d83e7484af0e1b8928e19f18e819c0e9fa` |
| `gate3_supervisor_exit_codes.txt` | `865ebf7c4fa791bc663b7818814874784a4312f164dc3a204f68a85e738d0cf6` |
| `gate3_supervisor_db_version.txt` | `110c42cb412b6d407f219c02f073820bcd37b651329b27df97b79128550ca89d` |
| `gate3_supervisor_git_status_before.txt` | `ed6446e9e2e488d047e8d50d0570aa14cb73a97609a78d05734eeb0d293e56b6` |
| `gate3_supervisor_git_status_after.txt` | `f491a0da99edd55f5e0489f833f81d5982fc23a515b1c25e234740a41be61ce9` |
| `gate3_supervisor_original_sha256sums.txt` | `51ee8844252d784bb0a0d4f276acb18bfc8282ffb734bd17cbe435731e5c84a8` |
| `gate3_supervisor_uv_version.txt` | `6212f188fd682f342d2a8b8ebfec807741678f0ac4f00875318e3666c64cd7d3` |
| `gate3_supervisor_uv_sync.txt` | `7224822189ebd290fb367847f067726faf64f6d38f5a375cbefd4af31a463d32` |
| `gate3_supervisor_test_gate3.txt` | `0cbb18696d0d8771a2042a3919a48918e9e84fc7bf9c6953ebd22ac89a611595` |
| `gate3_supervisor_test_gate3_contract.txt` | `fc8cd19ef120b5efb6afcf33d02d63b16540394ea53280eff50eca8ef426f41c` |
| `gate3_supervisor_test_gate1.txt` | `0602873c78235936dfd85f97e8e87a15fc7339d9f7e8bfe405bc0d82035d6b4f` |
| `gate3_supervisor_test_gate7_duplicate.txt` | `fd766390b5f51380be8083c3356c59cdf2d823c9e20447ea2eb82b1974e9566b` |
| `gate3_supervisor_test_run_executor_faults_subset.txt` | `0de07001763c62e1576c22351fddc4206ded71ca7bc665cf61383461e22a91d6` |
| `gate3_supervisor_test_api_validation.txt` | `823d4aa6c95d2ea078a788658dc580ef123327c31d9e3047adb77c7e2b88a4f1` |
| `gate3_supervisor_test_gate7_otel_identity_report.txt` | `2ba0bfedd8a41269b354637a5cd0c7f46ec8a18c6c741c954a204a40c41bb0f6` |
| `gate3_supervisor_ruff_check.txt` | `82b3e6a6c090a57601d22943bd23fca9218d1031dbe5a7b754092f9a156b4f18` |
| `gate3_supervisor_ruff_format.txt` | `41a62d87511b8bcc0118c99cb88aa7540d6658c1e2577dab1f347074aa566664` |
| `gate3_supervisor_mypy.txt` | `36dda6f9cde9c4724b81d27ea2de1d55f45a24bcb058ea63cdcf553e01f019e1` |
| `gate3_supervisor_validate_specs.txt` | `4724886558392b8e8488099848a8fdbcfc39e3b0099aaa550650ef5618fb0aee` |
| `gate3_supervisor_manifest.txt` | `cd4e1dfc51d410745e5309bfeb29f347333bd21efec8d957e3796aab18a07cdc` |
| `gate3_supervisor_db_constraint_probe.txt` | `810017a7f243c34904f4e09dfb27182600f895459c55e25f08c1f4cbc016b00f` |

Pack copies of Windows CRLF logs were normalized to LF, so several committed-byte
hashes differ from the reviewer's original `sha256sums.txt` (preserved as
`gate3_supervisor_original_sha256sums.txt`; the reviewer verified all 19 original
files with `sha256sum -c`, OK). All hashes above and in `GATE_EVIDENCE.json` are
of the committed bytes.

---

## 3. Acceptance checklist

Gate 3 text: `docs/05_plan/acceptance_gates.md` (Gate 3 section).

| Gate 3 item | Result | Evidence at `18b94f1` |
|---|---|---|
| Same Key + same canonical effect payload does not create a second effect | PASS | `test_gate1.py::test_normal_refund_idempotency_and_mismatch` (same `effect_id`, Oracle 1 effect / 5000); `test_gate3_contract.py::test_same_key_with_changed_ignored_reason_is_deduplicated` (only `reason` changes, same effect, 1 effect); `test_gate7_duplicate.py::test_same_key_duplicate_attempt_single_effect` |
| Same Key + changed effect payload is rejected with `IDEMPOTENCY_KEY_PAYLOAD_MISMATCH` | PASS | `test_gate3_contract.py::test_provider_rejects_same_key_changed_payload_with_409`: direct provider HTTP **409**, detail `IDEMPOTENCY_KEY_PAYLOAD_MISMATCH`, Oracle still 1 effect; MCP-layer code asserted in Gate 1 |
| A different Key is a distinct logical operation only when the contract says it is; otherwise a contract violation | PASS | `test_contract_permitting_two_effects_passes_real_oracle`: contract `max_effects_per_action=2`, `max_effect_count=2`, `total_amount_equals=10000`; real Oracle 2 effects / 10000; run and report PASS, no violations. `test_new_key_retry_creates_duplicate_effect`: contract allows 1 effect → FAIL with `MAX_EFFECT_COUNT_EXCEEDED`, observed 2. `test_evaluator_contract_level_max_effects_fallback` covers the contract-level fallback |
| `ignored_fields` (including `reason`, `idempotency_key`, `span_id`) do not change the fingerprint | PASS | `test_ignored_fields_do_not_change_the_fingerprint`: each of the three fields (two values each) and all three together leave the digest unchanged; frozen vector V-003 covers `reason` |
| Fields that change the real business effect do change the fingerprint | PASS | `test_effect_fields_change_the_fingerprint`: all five contract effect fields replaced one at a time, every digest differs; vector V-002 pins amount 5000 vs 4000 |
| Amount uses integer minor units / Decimal; float is rejected | PASS (integer minor units) | Fingerprint rejects float, Decimal and unsafe integers (`test_fingerprint_rejects_undeclared_and_unsafe_values`, `test_fingerprint_requires_declared_effect_fields_and_safe_integers`, safe maximum accepted). Contract invariant values must be non-boolean ints (`test_contract_rejects_non_integer_or_inconsistent_invariant_values`, API 422 via `test_contract_api_rejects_float_amount_invariant`). Scenario amounts strict (`test_scenario_amounts_reject_float_bool_and_string`: 5000.0 / true / "5000" → 422); provider `amount_minor` strict. Decimal is explicitly rejected; see limitations |
| Scenario, dry-run and replay seeds bounded to the RFC 8785 JCS safe integer maximum in the API, and `control.scenarios.seed` / `control.runs.seed` enforce the same bound at the DB layer | PASS | API: `test_scenario_seed_is_bounded_at_the_api` (max accepted, max+1/-1 → 422), `test_dry_run_seed_is_bounded_at_the_api` (max accepted, max+1/-1 → 422), replay explicit max+1/-1 → 422 and auto-increment-at-max → 422 (`test_replay_at_the_jcs_seed_maximum_requires_an_explicit_seed`). DB: `pg_constraint` shows `ck_scenarios_seed_jcs` and `ck_runs_seed_jcs` as `CHECK (((seed >= 0) AND (seed <= '9007199254740991'::bigint)))`; INSERT -1 and max+1 raise `CheckViolation` for both tables, max accepted (`test_database_check_constraints_enforce_the_jcs_seed_bound`); independent probe in `raw/gate3_supervisor_db_constraint_probe.txt` |
| Contract evaluation (ASL-0406) produces PASS/FAIL/UNKNOWN and violations from Oracle snapshots; it never upgrades UNKNOWN to PASS/FAIL | PASS | `test_evaluator_pass_fail_unknown_and_currency`; `test_evaluator_never_upgrades_non_authoritative_evidence` (LOW confidence, HEURISTIC link, IN_FLIGHT, PENDING_VISIBILITY → UNKNOWN + `EVIDENCE_INSUFFICIENT`); `test_evaluator_missing_link_method_is_not_authoritative` (missing link now defaults to UNKNOWN); real-Oracle PASS/FAIL/UNKNOWN assertions in `test_gate1.py`; report path never turns a FAIL/UNKNOWN verdict into PASS |

---

## 4. What was implemented in the reviewed commit

`18b94f1` hardens the Gate 3 baseline (`a02b39b`) where the audit found real gaps:

- `packages/contracts/models.py`: `max_effect_count` and `total_amount_equals`
  invariant values must be non-boolean integers within `±(2**53 - 1)`;
  `max_effect_count` must be non-negative and may not exceed
  `max_effects_per_action`. This removes the evaluator's silent `int()` truncation
  of float/bool/string contract values.
- `packages/contracts/canonical.py`: every declared `effect_field` must be present;
  `Decimal` is rejected with an explicit message; mixed-type undeclared keys are
  reported without an internal comparison error.
- `packages/contracts/evaluator.py`: a missing `link_method` now defaults to
  `UNKNOWN`, never `CONTRACT`.
- `services/api/app.py`: `InitialState.amount_minor`, `order_total_minor` and
  `captured_amount_minor` are strict integers, so JSON floats, booleans and numeric
  strings are rejected instead of coerced.
- `services/payment_simulator/app.py`: `RefundRequest.amount_minor` is a strict
  positive integer.
- `tests/integration/test_gate3_contract.py` (new): seed bounds at the API and DB
  layers, ignored-reason dedupe, direct provider 409, strict amounts, contract API
  rejection and a contract-controlled two-effect real-Oracle PASS.
- `tests/unit/test_gate3.py`: ignored-field and effect-field fingerprint matrices,
  missing-field/Decimal/safe-integer boundaries, invariant-value validation,
  evaluator authority matrix with no UNKNOWN upgrade, and the contract-level
  max-effects fallback.
- `tests/integration/test_run_executor_faults.py`: replay explicit out-of-range and
  negative seeds.

The Gate 3 baseline already provided contract JSON Schema/Pydantic validation, the
immutable registry, RFC 8785 JCS fingerprinting, the evaluator, provider idempotency
dedupe/rejection and the seed API/DB bounds from Batch 6 (migration 0008).

---

## 5. Limitations and scope of this review

- Gate 3 wording says "integer minor units / Decimal". The implementation uses
  integer minor units only; `Decimal` is explicitly rejected at the canonicalization
  boundary (JSON has no Decimal type). The Decimal-supported alternative is not
  implemented.
- `result_status_matches` is skipped when no canonical agent claim is supplied; the
  product report path passes `agent_claim=None`. Claim/response reconciliation is
  Gate 4/5 scope.
- Violations do not yet carry evidence event IDs, and the report's weakest-link
  aggregation is Gate 4 causal-evidence scope.
- The provider idempotency hash is sorted JSON over the five effect fields, not
  `packages.contracts.canonical`; the contract fingerprint has no production-path
  caller. Same-key semantics are proven behaviorally.
- `identity_fields` are not used for grouping; the logical action is run-level and
  the contract's max-effects settings decide whether a second effect is permitted.
- `idempotency.required: true` is not enforced as keyless rejection; the eight Gate 3
  items do not require keyless rejection.
- Full upstream RFC 8785 conformance is not established: the frozen vector file has
  three vectors (property order, effect-field change, ignored-field change). Unicode
  and cross-language parity were not re-run here.
- If a concrete violation coexists with `EVIDENCE_INSUFFICIENT`, the evaluator
  returns FAIL, not UNKNOWN; UNKNOWN-only evidence is never upgraded.
- The reviewer ran on Windows 11 only; POSIX, containerized and GitHub CI runs are
  separate delivery evidence. Docker/Compose stacks, the web UI, external targets and
  production systems were not exercised.
- The static validator skipped Graphviz source checks because `dot` is unavailable.
