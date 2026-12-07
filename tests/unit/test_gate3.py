"""Gate 3 contract, canonicalization and evaluator tests."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from jsonschema import ValidationError
from pydantic import ValidationError as PydanticValidationError

from packages.contracts.canonical import fingerprint
from packages.contracts.evaluator import evaluate_contract
from packages.contracts.loader import load_contract, load_raw, validate_contract
from packages.contracts.registry import ContractRegistry

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_CONTRACT = ROOT / "docs/04_api/examples/refund.contract.yaml"
EXAMPLE_VECTORS = ROOT / "docs/04_api/examples/fingerprint-test-vectors.json"
GATE1_CONTRACT = ROOT / "tests/fixtures/refund_gate1.contract.yaml"


def _snapshot(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "outcome": "COMMITTED",
        "confidence": "HIGH",
        "link_method": "CONTRACT",
        "effect_count": 1,
        "total_amount_minor": 5000,
        "currency": "USD",
        "effects": [{"provider_payment_id": "PAY-G1-001"}],
    }
    base.update(overrides)
    return base


def test_load_example_and_gate1_contracts() -> None:
    example = load_contract(EXAMPLE_CONTRACT)
    gate1 = load_contract(GATE1_CONTRACT)
    assert example.contract_id == "refund-write-v1"
    assert gate1.contract_id == "refund-gate1-v1"
    assert gate1.idempotency.key_field == "idempotency_key"


def test_rfc8785_fingerprint_vectors() -> None:
    contract = load_contract(EXAMPLE_CONTRACT)
    vectors = json.loads(EXAMPLE_VECTORS.read_text(encoding="utf-8"))["vectors"]
    for vector in vectors:
        if "payload_a" in vector:
            assert fingerprint(vector["payload_a"], contract) == (
                vector.get("expected_sha256") or vector.get("expected_sha256_a")
            ), vector["id"]
        if "payload_b" in vector and "expected_sha256_b" in vector:
            assert fingerprint(vector["payload_b"], contract) == vector["expected_sha256_b"], (
                vector["id"]
            )
        if vector.get("expected_same_fingerprint") is True and "payload_b" in vector:
            assert fingerprint(vector["payload_a"], contract) == fingerprint(
                vector["payload_b"], contract
            ), vector["id"]


def test_fingerprint_rejects_undeclared_and_unsafe_values() -> None:
    contract = load_contract(EXAMPLE_CONTRACT)
    valid = {
        "refund_case_id": "CASE-POC-001",
        "order_id": "ORDER-POC-001",
        "provider_payment_id": "PAY-POC-001",
        "amount_minor": 5000,
        "currency": "USD",
    }
    with pytest.raises(ValueError, match="undeclared"):
        fingerprint({**valid, "extra": 1}, contract)
    with pytest.raises(TypeError, match="float"):
        fingerprint({**valid, "amount_minor": 5000.5}, contract)
    with pytest.raises(ValueError, match="safe range"):
        fingerprint({**valid, "amount_minor": 9007199254740992}, contract)


def test_ignored_fields_do_not_change_the_fingerprint() -> None:
    contract = load_contract(EXAMPLE_CONTRACT)
    base = {
        "refund_case_id": "CASE-POC-001",
        "order_id": "ORDER-POC-001",
        "provider_payment_id": "PAY-POC-001",
        "amount_minor": 5000,
        "currency": "USD",
    }
    baseline = fingerprint(base, contract)
    changes = {
        "reason": ("Customer request", "Customer asked for a refund"),
        "idempotency_key": ("key-a", "key-b"),
        "span_id": ("span-a", "span-b"),
    }
    assert set(changes) <= set(contract.ignored_fields)
    for field, values in changes.items():
        for value in values:
            assert fingerprint({**base, field: value}, contract) == baseline, field
    combined = {**base, **{field: values[1] for field, values in changes.items()}}
    assert fingerprint(combined, contract) == baseline


def test_effect_fields_change_the_fingerprint() -> None:
    contract = load_contract(EXAMPLE_CONTRACT)
    base = {
        "refund_case_id": "CASE-POC-001",
        "order_id": "ORDER-POC-001",
        "provider_payment_id": "PAY-POC-001",
        "amount_minor": 5000,
        "currency": "USD",
    }
    baseline = fingerprint(base, contract)
    replacements = {
        "refund_case_id": "CASE-POC-002",
        "order_id": "ORDER-POC-002",
        "provider_payment_id": "PAY-POC-002",
        "amount_minor": 4000,
        "currency": "EUR",
    }
    assert set(replacements) == set(contract.effect_fields)
    for field, value in replacements.items():
        assert fingerprint({**base, field: value}, contract) != baseline, field


def test_fingerprint_requires_declared_effect_fields_and_safe_integers() -> None:
    contract = load_contract(EXAMPLE_CONTRACT)
    base = {
        "refund_case_id": "CASE-POC-001",
        "order_id": "ORDER-POC-001",
        "provider_payment_id": "PAY-POC-001",
        "amount_minor": 5000,
        "currency": "USD",
    }
    for field in contract.effect_fields:
        payload = dict(base)
        del payload[field]
        with pytest.raises(ValueError, match="missing effect fields"):
            fingerprint(payload, contract)
    with pytest.raises(TypeError, match="Decimal"):
        fingerprint({**base, "amount_minor": Decimal(5000)}, contract)
    assert fingerprint({**base, "amount_minor": 9007199254740991}, contract)
    with pytest.raises(ValueError, match="undeclared"):
        mixed: dict[Any, Any] = dict(base)
        mixed[1] = "x"
        fingerprint(mixed, contract)


def test_contract_rejects_non_integer_or_inconsistent_invariant_values() -> None:
    raw = load_raw(EXAMPLE_CONTRACT)
    for bad_value in (5000.5, True, "5000", 9007199254740992):
        changed = json.loads(json.dumps(raw))
        invariant = next(
            item for item in changed["invariants"] if item["type"] == "total_amount_equals"
        )
        invariant["value"] = bad_value
        with pytest.raises(PydanticValidationError):
            validate_contract(changed)
    changed = json.loads(json.dumps(raw))
    max_invariant = next(
        item for item in changed["invariants"] if item["type"] == "max_effect_count"
    )
    max_invariant["value"] = changed["max_effects_per_action"] + 1
    with pytest.raises(PydanticValidationError):
        validate_contract(changed)


def test_evaluator_never_upgrades_non_authoritative_evidence() -> None:
    contract = load_contract(GATE1_CONTRACT)
    variants: list[dict[str, Any]] = [
        {"confidence": "LOW"},
        {"link_method": "HEURISTIC"},
        {"outcome": "IN_FLIGHT", "effect_count": 0},
        {"outcome": "PENDING_VISIBILITY", "effect_count": 0},
    ]
    for overrides in variants:
        verdict = evaluate_contract(contract, _snapshot(**overrides), agent_claim="succeeded")
        assert verdict["result"] == "UNKNOWN", overrides
        assert verdict["violations"][0]["code"] == "EVIDENCE_INSUFFICIENT"
        assert verdict["confidence"] == "UNKNOWN"
        assert verdict["link_method"] == "UNKNOWN"


def test_evaluator_missing_link_method_is_not_authoritative() -> None:
    contract = load_contract(GATE1_CONTRACT)
    snapshot = _snapshot()
    snapshot.pop("link_method")
    verdict = evaluate_contract(contract, snapshot, agent_claim="succeeded")
    assert verdict["result"] == "UNKNOWN"
    assert verdict["violations"][0]["code"] == "EVIDENCE_INSUFFICIENT"


def test_evaluator_contract_level_max_effects_fallback() -> None:
    contract = load_contract(GATE1_CONTRACT).model_copy(deep=True)
    contract.invariants = []
    contract.max_effects_per_action = 2
    snapshot = _snapshot(
        effect_count=2,
        total_amount_minor=10000,
        effects=[
            {"provider_payment_id": "PAY-G1-001"},
            {"provider_payment_id": "PAY-G1-001"},
        ],
    )
    allowed = evaluate_contract(contract, snapshot, agent_claim="succeeded")
    assert allowed["result"] == "PASS"
    assert allowed["violations"] == []

    contract.max_effects_per_action = 1
    denied = evaluate_contract(contract, snapshot, agent_claim="succeeded")
    assert denied["result"] == "FAIL"
    assert [violation["invariant_id"] for violation in denied["violations"]] == [
        "CONTRACT-MAX-EFFECTS"
    ]


def test_contract_schema_rejects_unknown_field_and_missing_key_field() -> None:
    raw = load_raw(EXAMPLE_CONTRACT)
    raw["unknown_field"] = True
    with pytest.raises(ValidationError):
        validate_contract(raw)

    raw = load_raw(EXAMPLE_CONTRACT)
    raw["idempotency"]["required"] = True
    del raw["idempotency"]["key_field"]
    with pytest.raises(ValidationError):
        validate_contract(raw)


def test_contract_version_is_immutable() -> None:
    contract = load_contract(GATE1_CONTRACT)
    registry = ContractRegistry()
    digest = registry.register(contract)
    assert registry.register(contract) == digest
    changed = contract.model_copy(update={"description": "different content"})
    with pytest.raises(ValueError, match="immutable"):
        registry.register(changed)


def test_evaluator_allows_multiple_effects_only_when_contract_permits() -> None:
    contract = load_contract(GATE1_CONTRACT).model_copy(deep=True)
    contract.max_effects_per_action = 2
    contract.invariants = [
        invariant
        for invariant in contract.invariants
        if invariant.id in {"REFUND-001", "REFUND-002", "REFUND-003", "REFUND-004", "REFUND-005"}
    ]
    for invariant in contract.invariants:
        if invariant.id == "REFUND-001":
            invariant.value = 2
        if invariant.id == "REFUND-002":
            invariant.value = 10000
    snapshot = _snapshot(
        effect_count=2,
        total_amount_minor=10000,
        effects=[
            {"provider_payment_id": "PAY-G1-001"},
            {"provider_payment_id": "PAY-G1-001"},
        ],
    )
    allowed = evaluate_contract(contract, snapshot, agent_claim="succeeded")
    assert allowed["result"] == "PASS"

    contract.max_effects_per_action = 1
    for invariant in contract.invariants:
        if invariant.id == "REFUND-001":
            invariant.value = 1
        if invariant.id == "REFUND-002":
            invariant.value = 5000
    denied = evaluate_contract(contract, snapshot, agent_claim="succeeded")
    assert denied["result"] == "FAIL"


def test_evaluator_pass_fail_unknown_and_currency() -> None:
    contract = load_contract(GATE1_CONTRACT)

    passed = evaluate_contract(contract, _snapshot(), agent_claim="succeeded")
    assert passed["result"] == "PASS"
    assert passed["violations"] == []
    assert passed["link_method"] == "CONTRACT"
    assert passed["confidence"] == "HIGH"

    failed = evaluate_contract(
        contract,
        _snapshot(
            effect_count=2,
            total_amount_minor=10000,
            effects=[
                {"provider_payment_id": "PAY-G1-001"},
                {"provider_payment_id": "PAY-G1-001"},
            ],
        ),
        agent_claim="succeeded",
    )
    assert failed["result"] == "FAIL"
    codes = {violation["code"] for violation in failed["violations"]}
    assert {"MAX_EFFECT_COUNT_EXCEEDED", "TOTAL_AMOUNT_MISMATCH"} <= codes

    unknown = evaluate_contract(
        contract,
        _snapshot(outcome="UNKNOWN", confidence="UNKNOWN", effect_count=0, effects=[]),
        agent_claim="succeeded",
    )
    assert unknown["result"] == "UNKNOWN"
    assert unknown["violations"][0]["code"] == "EVIDENCE_INSUFFICIENT"

    currency = evaluate_contract(
        contract,
        _snapshot(currency="EUR", effects=[{"provider_payment_id": "PAY-G1-001"}]),
        agent_claim="succeeded",
    )
    assert currency["result"] == "FAIL"
    assert "CURRENCY_MISMATCH" in {v["code"] for v in currency["violations"]}
