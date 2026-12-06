"""Contract evaluator: Oracle snapshot + Effect Contract -> verdict (Gate 3)."""

from __future__ import annotations

from typing import Any

from packages.contracts.models import EffectContract, Invariant

LINK_STRENGTH = {"EXPLICIT": 3, "CONTRACT": 2, "HEURISTIC": 1, "UNKNOWN": 0}
CONFIDENCE_STRENGTH = {"HIGH": 3, "MEDIUM": 2, "LOW": 1, "UNKNOWN": 0}


def _weakest(values: list[str], strength: dict[str, int], fallback: str) -> str:
    if not values:
        return fallback
    return min(values, key=lambda value: strength.get(value, 0))


def _violation(invariant: Invariant, observed: Any, expected: Any, code: str) -> dict[str, Any]:
    return {
        "invariant_id": invariant.id,
        "code": code,
        "expected": expected,
        "observed": observed,
    }


def evaluate_contract(
    contract: EffectContract,
    snapshot: dict[str, Any],
    *,
    agent_claim: str | None = None,
) -> dict[str, Any]:
    """Evaluate contract invariants against an Oracle snapshot.

    UNKNOWN evidence never becomes PASS or FAIL. Only authoritative snapshots
    can produce PASS/FAIL; violations use the frozen code registry.
    """
    outcome = snapshot.get("outcome")
    confidence = snapshot.get("confidence", "UNKNOWN")
    link_method = snapshot.get("link_method", "CONTRACT")
    effect_count = int(snapshot.get("effect_count") or 0)
    amount = int(snapshot.get("total_amount_minor") or 0)
    currency = snapshot.get("currency")
    effects = snapshot.get("effects") or []

    authoritative = (
        outcome in {"COMMITTED", "FAILED_CONFIRMED", "CANCELLED_BEFORE_COMMIT", "NOT_DISPATCHED"}
        and confidence in {"HIGH", "MEDIUM"}
        and link_method in {"EXPLICIT", "CONTRACT"}
    )
    if not authoritative:
        return {
            "result": "UNKNOWN",
            "outcome": outcome,
            "confidence": "UNKNOWN",
            "link_method": "UNKNOWN",
            "violations": [
                {
                    "invariant_id": "EVIDENCE",
                    "code": "EVIDENCE_INSUFFICIENT",
                    "expected": "authoritative Oracle evidence",
                    "observed": {
                        "outcome": outcome,
                        "confidence": confidence,
                        "link_method": link_method,
                    },
                }
            ],
            "effect_count": effect_count,
            "total_amount_minor": amount,
        }

    if outcome == "NOT_DISPATCHED" and effect_count > 0:
        return {
            "result": "UNKNOWN",
            "outcome": outcome,
            "confidence": "UNKNOWN",
            "link_method": "UNKNOWN",
            "violations": [
                {
                    "invariant_id": "EVIDENCE",
                    "code": "EVIDENCE_INSUFFICIENT",
                    "expected": "no effect with a dispatch fence",
                    "observed": {"outcome": outcome, "effect_count": effect_count},
                }
            ],
            "effect_count": effect_count,
            "total_amount_minor": amount,
        }

    violations: list[dict[str, Any]] = []
    has_max_invariant = any(
        invariant.type == "max_effect_count" for invariant in contract.invariants
    )
    if not has_max_invariant and effect_count > contract.max_effects_per_action:
        violations.append(
            {
                "invariant_id": "CONTRACT-MAX-EFFECTS",
                "code": "MAX_EFFECT_COUNT_EXCEEDED",
                "expected": contract.max_effects_per_action,
                "observed": effect_count,
            }
        )
    for invariant in contract.invariants:
        if invariant.type == "max_effect_count":
            if effect_count > int(invariant.value):
                violations.append(
                    _violation(
                        invariant, effect_count, invariant.value, "MAX_EFFECT_COUNT_EXCEEDED"
                    )
                )
        elif invariant.type == "total_amount_equals":
            if effect_count > 0 and amount != int(invariant.value):
                violations.append(
                    _violation(invariant, amount, invariant.value, "TOTAL_AMOUNT_MISMATCH")
                )
        elif invariant.type == "currency_equals":
            if effect_count > 0 and currency != invariant.value:
                violations.append(
                    _violation(invariant, currency, invariant.value, "CURRENCY_MISMATCH")
                )
        elif invariant.type == "field_equals" and invariant.field:
            for effect in effects:
                if effect.get(invariant.field) != invariant.value:
                    violations.append(
                        _violation(
                            invariant,
                            effect.get(invariant.field),
                            invariant.value,
                            "FIELD_MISMATCH",
                        )
                    )
                    break
        elif invariant.type == "result_status_matches":
            # The product path does not always record a canonical agent claim.
            # Do not invent one and do not fail the contract solely because the
            # claim is absent; the Oracle effect invariants still apply.
            if agent_claim is None:
                continue
            if agent_claim == invariant.value and effect_count == 0:
                violations.append(
                    _violation(invariant, agent_claim, invariant.value, "FIELD_MISMATCH")
                )
        elif (
            invariant.type in {"authorization_required", "no_effect_before_approval"}
            and invariant.severity == "error"
        ):
            # These invariants need evidence outside the current Oracle snapshot.
            # Do not silently pass them; report insufficient evidence.
            violations.append(
                {
                    "invariant_id": invariant.id,
                    "code": "EVIDENCE_INSUFFICIENT",
                    "expected": invariant.description,
                    "observed": "not evaluated in Gate 3 snapshot",
                }
            )

    result = "FAIL" if any(v["code"] != "EVIDENCE_INSUFFICIENT" for v in violations) else "PASS"
    if result == "PASS" and any(v["code"] == "EVIDENCE_INSUFFICIENT" for v in violations):
        result = "UNKNOWN"

    return {
        "result": result,
        "outcome": outcome,
        "confidence": _weakest([confidence], CONFIDENCE_STRENGTH, "UNKNOWN"),
        "link_method": _weakest([link_method], LINK_STRENGTH, "UNKNOWN"),
        "violations": violations,
        "effect_count": effect_count,
        "total_amount_minor": amount,
    }
