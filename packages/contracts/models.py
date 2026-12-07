"""Pydantic models for the frozen Effect Contract schema (Gate 3)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

InvariantType = Literal[
    "max_effect_count",
    "total_amount_equals",
    "currency_equals",
    "authorization_required",
    "result_status_matches",
    "no_effect_before_approval",
    "field_equals",
]

MAX_SAFE_INTEGER = 2**53 - 1
_INTEGER_INVARIANT_TYPES = {"max_effect_count", "total_amount_equals"}


class IdempotencyConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    required: bool
    key_field: str | None = None
    key_scope: Literal["logical_action", "business_entity", "tenant_and_action"] = "logical_action"
    payload_mismatch_policy: Literal["reject", "unknown", "custom"]
    same_payload_policy: Literal["return_original", "return_in_progress", "wait_then_return"]
    canonicalization: Literal["jcs", "contract_canonical_v1"] = "contract_canonical_v1"

    @model_validator(mode="after")
    def _key_field_required_when_needed(self) -> IdempotencyConfig:
        if self.required and not self.key_field:
            raise ValueError("idempotency.key_field is required when idempotency.required is true")
        return self


class ReconciliationConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status_tool: str
    max_wait_seconds: int = Field(ge=0)
    poll_interval_ms: int | None = Field(default=None, ge=10)
    unknown_policy: Literal["report_unknown", "escalate", "fail_closed"]
    read_model_eventual: bool = True


class Invariant(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    type: InvariantType
    description: str
    field: str | None = None
    value: Any = None
    severity: Literal["error", "warning"] = "error"

    @model_validator(mode="after")
    def _numeric_values_are_safe_integers(self) -> Invariant:
        if self.type not in _INTEGER_INVARIANT_TYPES:
            return self
        value = self.value
        if not isinstance(value, int) or isinstance(value, bool):
            # Pydantic converts ValueError into ValidationError; TypeError would escape.
            raise ValueError(f"{self.type} invariant value must be an integer")  # noqa: TRY004
        if abs(value) > MAX_SAFE_INTEGER:
            raise ValueError(f"{self.type} invariant value exceeds the IEEE-754 safe range")
        if self.type == "max_effect_count" and value < 0:
            raise ValueError("max_effect_count invariant value must be non-negative")
        return self


class EffectContract(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contract_id: str = Field(min_length=1)
    version: int = Field(ge=1)
    operation: str = Field(min_length=1)
    tool_name: str = Field(min_length=1)
    description: str | None = None
    identity_fields: list[str] = Field(min_length=1)
    effect_fields: list[str] = Field(min_length=1)
    ignored_fields: list[str] = Field(default_factory=list)
    optional_effect_fields: list[str] = Field(default_factory=list)
    max_effects_per_action: int = Field(ge=0)
    idempotency: IdempotencyConfig
    reconciliation: ReconciliationConfig
    invariants: list[Invariant]
    contract_notes: str | None = None

    @model_validator(mode="after")
    def _field_sets_are_consistent(self) -> EffectContract:
        effect = set(self.effect_fields)
        optional = set(self.optional_effect_fields)
        ignored = set(self.ignored_fields)
        if len(effect) != len(self.effect_fields):
            raise ValueError("effect_fields contains duplicates")
        if len(optional) != len(self.optional_effect_fields):
            raise ValueError("optional_effect_fields contains duplicates")
        if len(ignored) != len(self.ignored_fields):
            raise ValueError("ignored_fields contains duplicates")
        if effect & optional:
            raise ValueError("effect_fields and optional_effect_fields overlap")
        if (effect | optional) & ignored:
            raise ValueError("effect fields and ignored_fields overlap")
        if self.idempotency.key_field and self.idempotency.key_field not in ignored:
            raise ValueError("idempotency key_field must be listed in ignored_fields")
        for invariant in self.invariants:
            if (
                invariant.type == "max_effect_count"
                and invariant.value > self.max_effects_per_action
            ):
                raise ValueError(
                    "max_effect_count invariant value must not exceed max_effects_per_action"
                )
        return self
