# Gate 3 — Contract correctness evidence

**Commit:** `a02b39b9db1101935cd5c052c878d5a85f64c18a` (`feat(g3): add effect contract engine, RFC 8785 fingerprint and evaluator`)
**Date:** 2026-12-03
**Environment:** Python 3.12.8, `rfc8785==0.1.4`, `jsonschema==4.26.0`, Pydantic 2.x.

---

## 1. Reproduce

```bash
uv run pytest tests/unit/test_gate3.py -v
uv run pytest -m integration -q
```

Raw output: `_GATE_EVIDENCE/raw/gate3_pytest.txt`; full suite **36 passed** (12 protocol + 17 integration + 7 unit-specific tests counted once).

---

## 2. Acceptance checklist

| Gate 3 item | Result | Evidence |
|---|---|---|
| Same Key + same canonical effect payload does not create a second effect | PASS | Gate 1 `test_normal_refund_idempotency_and_mismatch` (same key replay returns original effect); evaluator/registry tests |
| Same Key + changed effect payload is rejected | PASS | Gate 1 test returns `IDEMPOTENCY_KEY_PAYLOAD_MISMATCH`; no second effect |
| Different Key is a distinct logical operation only when the contract says it is | PASS (contract-controlled) | `test_evaluator_allows_multiple_effects_only_when_contract_permits`: max 2 contract → PASS, max 1 → FAIL |
| `ignored_fields` (reason/key/span) do not change fingerprint | PASS | `test_rfc8785_fingerprint_vectors` V-003; reason is excluded and expected digest matches |
| Fields that change the real effect do change fingerprint | PASS | V-002 amount 5000→4000; digest changes; expected SHA matches |
| Amount uses integer minor units / Decimal; float rejected | PASS | `test_fingerprint_rejects_undeclared_and_unsafe_values` rejects float and unsafe int |
| Contract schema/Pydantic validation; unknown fields rejected | PASS | `test_contract_schema_rejects_unknown_field_and_missing_key_field` |
| Contract version immutable | PASS | `test_contract_version_is_immutable` registry rejects changed content for the same `(contract_id, version)` |
| Contract Evaluator produces PASS/FAIL/UNKNOWN and violations | PASS | `test_evaluator_pass_fail_unknown_and_currency`; real-Oracle evaluator tests in `test_gate1.py` |
| Never upgrade UNKNOWN to PASS/FAIL | PASS | evaluator returns UNKNOWN + `EVIDENCE_INSUFFICIENT` for UNKNOWN snapshots |

Additional real-Oracle tests (in `tests/integration/test_gate1.py`):

- `test_contract_evaluator_passes_real_normal_refund` → PASS, no violations.
- `test_contract_evaluator_fails_real_duplicate` → FAIL with `MAX_EFFECT_COUNT_EXCEEDED` and `TOTAL_AMOUNT_MISMATCH`.

---

## 3. What was implemented

- `packages/contracts/models.py`:
  - Pydantic models for `EffectContract`, `IdempotencyConfig`, `ReconciliationConfig`, `Invariant`;
  - extra fields forbidden; field-set overlap checks; key field required only when `required=true`;
  - idempotency key must be listed in `ignored_fields`.
- `packages/contracts/loader.py`:
  - YAML/JSON loading;
  - Draft 2020-12 JSON Schema validation against `docs/04_api/effect-contract.schema.json`;
  - Pydantic validation.
- `packages/contracts/canonical.py`:
  - RFC 8785 JCS via `rfc8785`;
  - select only `effect_fields` + present `optional_effect_fields`;
  - reject undeclared fields, floats, unsafe integers, non-string keys;
  - SHA-256 fingerprint.
- `packages/contracts/evaluator.py`:
  - evaluates max effect count, total amount, currency, field equals, agent claim;
  - returns PASS/FAIL/UNKNOWN, violations using the frozen code registry, weakest link/confidence;
  - invariants requiring unavailable evidence return `EVIDENCE_INSUFFICIENT`, never a silent pass.
- `packages/contracts/registry.py`: in-memory immutable contract version registry.
- `tests/unit/test_gate3.py`: 7 tests; `tests/fixtures/refund_gate1.contract.yaml` for real data.

---

## 4. Limitations / deferred

- `authorization_required` and `no_effect_before_approval` invariants are declared but not evaluated in Gate 3; they return `EVIDENCE_INSUFFICIENT` when severity=error.
- `result_status_matches` is basic: it compares a supplied Agent claim with the invariant value and rejects a success claim when the Oracle sees zero effects. Full claim/response reconciliation belongs to Gate 4/5.
- The contract registry is in-memory; persistence into `control.effect_contracts` and API create flows are Gate 5 product work.
- “Different key” semantics are represented through contract `max_effects_per_action` / identity fields; there is no per-key history query in Gate 3.
- RFC 8785 is exercised against the frozen vectors plus unsafe-value rejection; a full upstream JCS conformance suite remains a Gate 3 hardening item.
- Contract evaluator uses the Oracle snapshot only; correlation/evidence-link aggregation is Gate 4.
