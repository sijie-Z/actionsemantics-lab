"""RFC 8785 canonicalization and semantic payload fingerprints (Gate 3)."""

from __future__ import annotations

import hashlib
import math
from decimal import Decimal
from typing import Any

import rfc8785

from packages.contracts.models import EffectContract


def canonical_bytes(value: Any) -> bytes:
    """Canonicalize a JSON-compatible value with RFC 8785 JCS."""
    return rfc8785.dumps(value)


def _reject_unsafe_numbers(value: Any) -> None:
    if isinstance(value, bool):
        return
    if isinstance(value, Decimal):
        raise TypeError("Decimal is not allowed in effect payloads; use integer minor units")
    if isinstance(value, float):
        raise TypeError("float is not allowed in effect payloads")
    if isinstance(value, int):
        if abs(value) > 9007199254740991:
            raise ValueError("integer exceeds IEEE-754 safe range")
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError("object keys must be strings")
            _reject_unsafe_numbers(item)
    elif isinstance(value, list):
        for item in value:
            _reject_unsafe_numbers(item)


def effect_payload(payload: dict[str, Any], contract: EffectContract) -> dict[str, Any]:
    """Select exactly the contract's effect fields; reject undeclared fields."""
    allowed = set(contract.effect_fields) | set(contract.optional_effect_fields)
    declared = allowed | set(contract.identity_fields) | set(contract.ignored_fields)
    undeclared = set(payload) - declared
    if undeclared:
        raise ValueError(f"undeclared payload fields: {sorted(map(repr, undeclared))}")
    missing = [field for field in contract.effect_fields if field not in payload]
    if missing:
        raise ValueError(f"missing effect fields: {missing}")
    selected = {field: payload[field] for field in contract.effect_fields}
    for field in contract.optional_effect_fields:
        if field in payload:
            selected[field] = payload[field]
    _reject_unsafe_numbers(selected)
    return selected


def fingerprint(payload: dict[str, Any], contract: EffectContract) -> str:
    """SHA-256 over the RFC 8785 canonical effect payload."""
    canonical = canonical_bytes(effect_payload(payload, contract))
    return hashlib.sha256(canonical).hexdigest()


def is_finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
