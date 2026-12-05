"""Canonical fault-plan compiler and executable support matrix.

The control API, worker and dry-run endpoint must agree on what a fault plan
means. This module is the single source of truth for:

* the schema fault vocabulary and the executable subset;
* required injection layer and allowed trigger per fault type;
* product constraints (``max_fires=1``, attempt targeting, combinations);
* proxy/worker routing and the derived attempt plan.

``compile_fault_plan(mode="product")`` is strict: any unsupported fault raises
``FaultCompileError`` before a run is created. ``mode="replay"`` is equally
strict but also rejects proxy-layer faults, which the direct replay path cannot
execute. ``mode="dry_run"`` never raises for a well-formed but non-executable
plan; it reports per-fault reasons so a preview cannot imply that a real run
will accept the plan.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from services.faults.product_plan import (
    BEHAVIOUR_FAULT_TYPES,
    CLOSE_CLIENT_SSE,
    DELAY_VISIBILITY,
    DETACH_AND_DELAY_COMMIT,
    DROP_BEFORE_FORWARD,
    DROP_RESPONSE,
    RETURN_TIMEOUT,
    SIMULATED_FAULT_TYPES,
    ProductFaultPlanError,
    parse_fault_plan,
)

CompileMode = Literal["product", "replay", "dry_run"]
FaultRoute = Literal["proxy", "worker"]

BLIND_RETRY_STRATEGY = "blind_retry_after_timeout"
BLIND_RETRY_COMPANION_FAULTS = frozenset({DETACH_AND_DELAY_COMMIT, DELAY_VISIBILITY})

SCHEMA_FAULT_TYPES = frozenset(
    {
        "drop_before_forward",
        "return_timeout_to_client",
        "drop_response_after_commit",
        "close_client_sse",
        "detach_and_delay_commit",
        "delay_visibility",
        "duplicate_delivery",
        "concurrent_attempt",
        "crash_after_commit",
        "duplicate_logical_attempt_same_key",
        "retry_with_changed_effect_payload",
        "retry_with_new_idempotency_key",
        "concurrent_duplicate_requests",
        "crash_after_backend_success_before_response_record",
        "header_body_method_mismatch",
        "header_body_tool_name_mismatch",
        "sdk_header_mismatch_retry",
        "legacy_disconnect_without_cancel",
        "legacy_cancel_notification",
    }
)

SCHEMA_LAYERS = frozenset(
    {
        "client",
        "client_sdk",
        "proxy",
        "reference_server",
        "payment_simulator",
        "business_backend",
        "read_model",
        "agent",
        "test_driver",
    }
)

INJECTION_LAYER_ENUM = {
    "client": "CLIENT",
    "client_sdk": "CLIENT_SDK",
    "proxy": "PROXY",
    "reference_server": "REFERENCE_SERVER",
    "payment_simulator": "PAYMENT_SIMULATOR",
    "business_backend": "BUSINESS_BACKEND",
    "read_model": "READ_MODEL",
    "agent": "AGENT",
    "test_driver": "TEST_DRIVER",
}

DUPLICATE_SAME_KEY_FAULTS = frozenset(
    {
        "duplicate_logical_attempt_same_key",
        "duplicate_delivery",
        "concurrent_duplicate_requests",
        "retry_with_changed_effect_payload",
    }
)
DUPLICATE_NEW_KEY_FAULTS = frozenset(
    {
        "concurrent_attempt",
        "retry_with_new_idempotency_key",
    }
)
PROXY_FAULT_ORIGIN_FAULTS = frozenset(
    {
        "duplicate_delivery",
        "concurrent_duplicate_requests",
    }
)
CONCURRENT_FAULTS = frozenset(
    {
        "concurrent_attempt",
        "concurrent_duplicate_requests",
    }
)
CRASH_AFTER_BACKEND_SUCCESS_FAULTS = frozenset(
    {"crash_after_backend_success_before_response_record"}
)
DUPLICATE_FAULT_TYPES = DUPLICATE_SAME_KEY_FAULTS | DUPLICATE_NEW_KEY_FAULTS | CONCURRENT_FAULTS

SUPPORTED_PRODUCT_FAULTS = SIMULATED_FAULT_TYPES | BEHAVIOUR_FAULT_TYPES

FAULT_TRIGGER_ALLOWLIST: dict[str, frozenset[str]] = {
    DROP_BEFORE_FORWARD: frozenset({"proxy.request.received"}),
    RETURN_TIMEOUT: frozenset({"server.downstream.accepted", "provider.effect.committed"}),
    DROP_RESPONSE: frozenset({"provider.effect.committed"}),
    CLOSE_CLIENT_SSE: frozenset({"server.downstream.accepted", "provider.effect.committed"}),
    DETACH_AND_DELAY_COMMIT: frozenset({"server.downstream.accepted"}),
    DELAY_VISIBILITY: frozenset({"provider.effect.committed"}),
    "duplicate_logical_attempt_same_key": frozenset(
        {"server.downstream.accepted", "agent.retry.decision"}
    ),
    "duplicate_delivery": frozenset({"proxy.request.received", "server.downstream.accepted"}),
    "retry_with_new_idempotency_key": frozenset({"agent.retry.decision"}),
    "retry_with_changed_effect_payload": frozenset({"agent.retry.decision"}),
    "concurrent_duplicate_requests": frozenset({"provider.effect.accepted"}),
    "concurrent_attempt": frozenset({"agent.retry.decision"}),
    "crash_after_backend_success_before_response_record": frozenset(
        {"server.downstream.accepted", "provider.effect.committed"}
    ),
}

_SCHEMA_ONLY_REASONS = {
    "crash_after_commit": (
        "crash_after_commit is not executable; use "
        "crash_after_backend_success_before_response_record"
    ),
    "header_body_method_mismatch": (
        "header/body method mismatch is a strict-proxy check, not an injectable fault"
    ),
    "header_body_tool_name_mismatch": (
        "header/body tool-name mismatch is a strict-proxy check, not an injectable fault"
    ),
    "sdk_header_mismatch_retry": "SDK header mismatch retry is not executable in the product path",
    "legacy_disconnect_without_cancel": (
        "legacy disconnect without cancellation is not executable in the product path"
    ),
    "legacy_cancel_notification": (
        "legacy cancellation-notification injection is not executable in the product path"
    ),
}


@dataclass(frozen=True)
class FaultCapability:
    """Static support declaration for one schema fault type."""

    fault_type: str
    executable: bool
    route: FaultRoute | None
    required_layer: str | None
    allowed_triggers: frozenset[str]
    reason: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "type": self.fault_type,
            "executable": self.executable,
            "route": self.route,
            "required_layer": self.required_layer,
            "allowed_triggers": sorted(self.allowed_triggers),
            "reason": self.reason,
        }


FAULT_CAPABILITIES: dict[str, FaultCapability] = {
    DROP_BEFORE_FORWARD: FaultCapability(
        DROP_BEFORE_FORWARD,
        executable=True,
        route="proxy",
        required_layer="proxy",
        allowed_triggers=FAULT_TRIGGER_ALLOWLIST[DROP_BEFORE_FORWARD],
    ),
    RETURN_TIMEOUT: FaultCapability(
        RETURN_TIMEOUT,
        executable=True,
        route="proxy",
        required_layer="proxy",
        allowed_triggers=FAULT_TRIGGER_ALLOWLIST[RETURN_TIMEOUT],
    ),
    DROP_RESPONSE: FaultCapability(
        DROP_RESPONSE,
        executable=True,
        route="proxy",
        required_layer="proxy",
        allowed_triggers=FAULT_TRIGGER_ALLOWLIST[DROP_RESPONSE],
    ),
    DETACH_AND_DELAY_COMMIT: FaultCapability(
        DETACH_AND_DELAY_COMMIT,
        executable=True,
        route="worker",
        required_layer="payment_simulator",
        allowed_triggers=FAULT_TRIGGER_ALLOWLIST[DETACH_AND_DELAY_COMMIT],
    ),
    DELAY_VISIBILITY: FaultCapability(
        DELAY_VISIBILITY,
        executable=True,
        route="worker",
        required_layer="read_model",
        allowed_triggers=FAULT_TRIGGER_ALLOWLIST[DELAY_VISIBILITY],
    ),
    CLOSE_CLIENT_SSE: FaultCapability(
        CLOSE_CLIENT_SSE,
        executable=True,
        route="worker",
        required_layer="test_driver",
        allowed_triggers=FAULT_TRIGGER_ALLOWLIST[CLOSE_CLIENT_SSE],
    ),
    **{
        fault_type: FaultCapability(
            fault_type,
            executable=True,
            route="worker",
            required_layer=None,
            allowed_triggers=FAULT_TRIGGER_ALLOWLIST[fault_type],
        )
        for fault_type in BEHAVIOUR_FAULT_TYPES
    },
    **{
        fault_type: FaultCapability(
            fault_type,
            executable=False,
            route=None,
            required_layer=None,
            allowed_triggers=frozenset(),
            reason=reason,
        )
        for fault_type, reason in _SCHEMA_ONLY_REASONS.items()
    },
}


class FaultCompileError(ValueError):
    """A fault plan cannot be executed in the requested mode."""

    def __init__(self, message: str, *, reasons: tuple[str, ...] = ()) -> None:
        super().__init__(message)
        self.reasons = reasons or (message,)


@dataclass(frozen=True)
class CompiledFault:
    """One normalized fault with its executable decision."""

    raw: dict[str, Any] = field(repr=False)
    id: str
    type: str
    declared_layer: str
    trigger: str
    max_fires: int
    at_ms: int
    delay_ms: int
    params: dict[str, Any]
    attempt_targets: tuple[int, ...] | None
    route: FaultRoute | None
    capability: FaultCapability
    reasons: tuple[str, ...] = ()

    @property
    def executable(self) -> bool:
        return not self.reasons

    @property
    def injection_layer_enum(self) -> str:
        return INJECTION_LAYER_ENUM[self.declared_layer]

    def as_support_row(self) -> dict[str, Any]:
        row = self.capability.as_dict()
        row.update(
            {
                "id": self.id,
                "declared_layer": self.declared_layer,
                "trigger": self.trigger,
                "max_fires": self.max_fires,
                "attempt_targets": list(self.attempt_targets or ()),
                "executable": self.executable,
                "reasons": list(self.reasons),
            }
        )
        return row

    def as_scheduler_dict(self) -> dict[str, Any]:
        """Return the shape consumed by ``DeterministicScheduler``."""

        return {
            "id": self.id,
            "layer": self.declared_layer,
            "type": self.type,
            "trigger": self.trigger,
            "at_ms": self.at_ms,
            "delay_ms": self.delay_ms,
            "max_fires": self.max_fires,
            "params": self.params,
        }


@dataclass(frozen=True)
class CompiledFaultPlan:
    """The result of compiling one scenario fault plan."""

    mode: CompileMode
    items: tuple[CompiledFault, ...]
    plan_reasons: tuple[str, ...]
    attempt_plan: dict[str, Any]

    @property
    def executable(self) -> bool:
        return not self.plan_reasons and all(item.executable for item in self.items)

    @property
    def reasons(self) -> tuple[str, ...]:
        values = list(self.plan_reasons)
        for item in self.items:
            values.extend(item.reasons)
        return tuple(dict.fromkeys(values))

    @property
    def proxy_items(self) -> tuple[CompiledFault, ...]:
        return tuple(item for item in self.items if item.route == "proxy")

    @property
    def worker_items(self) -> tuple[CompiledFault, ...]:
        return tuple(item for item in self.items if item.route == "worker")

    @property
    def executable_items(self) -> tuple[CompiledFault, ...]:
        return tuple(item for item in self.items if item.executable)

    @property
    def proxy_fault(self) -> CompiledFault | None:
        proxies = self.proxy_items
        return proxies[0] if proxies else None

    def support_rows(self) -> list[dict[str, Any]]:
        return [item.as_support_row() for item in self.items]

    def worker_raw_faults(self) -> list[dict[str, Any]]:
        return [dict(item.raw) for item in self.worker_items]

    def scheduler_items(self) -> list[dict[str, Any]]:
        return [item.as_scheduler_dict() for item in self.items]

    def ledger_rows(self) -> list[dict[str, Any]]:
        """Rows for ``control.fault_executions``; only executable faults."""

        return [
            {
                "fault_id": item.id,
                "fault_type": item.type,
                "injection_layer": item.injection_layer_enum,
                "route": item.route,
                "trigger": item.trigger,
                "max_fires": item.max_fires,
                "attempt_origin": (
                    "PROXY_FAULT"
                    if item.route == "proxy" or item.type in PROXY_FAULT_ORIGIN_FAULTS
                    else "TEST_DRIVER"
                ),
            }
            for item in self.items
            if item.executable
        ]


def _structural_error(message: str) -> FaultCompileError:
    return FaultCompileError(message, reasons=(message,))


def _strict_int(value: Any, *, name: str, minimum: int, index: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise _structural_error(f"fault_plan[{index}].{name} must be an integer >= {minimum}")
    return value


def _parse_attempt_targets(raw: dict[str, Any], index: int) -> tuple[int, ...] | None:
    params = raw.get("params")
    if params is None:
        return None
    if not isinstance(params, dict):
        raise _structural_error(f"fault_plan[{index}].params must be an object")
    if "attempt_no" in params and "attempt_numbers" in params:
        raise _structural_error(
            f"fault_plan[{index}] cannot set both params.attempt_no and params.attempt_numbers"
        )
    if "attempt_no" in params:
        value = params["attempt_no"]
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise _structural_error(f"fault_plan[{index}].params.attempt_no must be a positive int")
        return (value,)
    if "attempt_numbers" in params:
        values = params["attempt_numbers"]
        if not isinstance(values, list) or not values:
            raise _structural_error(
                f"fault_plan[{index}].params.attempt_numbers must be a non-empty array"
            )
        targets: set[int] = set()
        for value in values:
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise _structural_error(
                    f"fault_plan[{index}].params.attempt_numbers must contain positive ints"
                )
            targets.add(value)
        return tuple(sorted(targets))
    return None


def _normalize_faults(fault_plan: Any) -> tuple[tuple[CompiledFault, ...], tuple[str, ...]]:
    if fault_plan is None:
        return (), ()
    if not isinstance(fault_plan, list):
        raise _structural_error("fault_plan must be an array")

    normalized: list[CompiledFault] = []
    seen_ids: set[str] = set()
    for index, raw in enumerate(fault_plan):
        if not isinstance(raw, dict):
            raise _structural_error(f"fault_plan[{index}] is not an object")
        fault_id = str(raw.get("id") or "").strip()
        if not fault_id:
            raise _structural_error(f"fault_plan[{index}] is missing an id")
        if fault_id in seen_ids:
            raise _structural_error("fault_plan contains duplicate fault ids")
        seen_ids.add(fault_id)
        fault_type = str(raw.get("type") or "").strip()
        if not fault_type:
            raise _structural_error(f"fault_plan[{index}] is missing a type")
        capability = FAULT_CAPABILITIES.get(fault_type)
        if capability is None:
            raise _structural_error(f"fault_plan[{index}] has unknown fault type: {fault_type}")
        layer = str(raw.get("layer") or "").strip()
        if not layer:
            raise _structural_error(f"fault_plan[{index}] is missing a layer")
        if layer not in SCHEMA_LAYERS:
            raise _structural_error(f"fault_plan[{index}] has unknown layer: {layer}")
        trigger = str(raw.get("trigger") or "").strip()
        if not trigger:
            raise _structural_error(f"fault_plan[{index}] is missing a trigger")
        max_fires = _strict_int(raw.get("max_fires", 1), name="max_fires", minimum=1, index=index)
        at_ms = _strict_int(raw.get("at_ms", 0), name="at_ms", minimum=0, index=index)
        delay_ms = _strict_int(raw.get("delay_ms", 0), name="delay_ms", minimum=0, index=index)
        raw_params = raw.get("params")
        if raw_params is not None and not isinstance(raw_params, dict):
            raise _structural_error(f"fault_plan[{index}].params must be an object")
        targets = _parse_attempt_targets(raw, index)
        normalized.append(
            CompiledFault(
                raw=dict(raw),
                id=fault_id,
                type=fault_type,
                declared_layer=layer,
                trigger=trigger,
                max_fires=max_fires,
                at_ms=at_ms,
                delay_ms=delay_ms,
                params=dict(raw_params or {}),
                attempt_targets=targets,
                route=capability.route,
                capability=capability,
            )
        )
    return tuple(normalized), ()


def build_attempt_plan(
    fault_types: set[str], *, requested_attempts: int | None = None
) -> dict[str, Any]:
    """Derive worker attempt semantics from fault types and strategy.

    The scenario strategy may require more attempts than the fault types imply
    (S-004's blind retry has no duplicate/retry fault). The caller passes that
    count explicitly; the plan never exceeds a bounded number of attempts.
    """

    same_key_duplicate = bool(fault_types & DUPLICATE_SAME_KEY_FAULTS)
    new_key_duplicate = bool(fault_types & DUPLICATE_NEW_KEY_FAULTS)
    duplicate = same_key_duplicate or new_key_duplicate
    derived_attempts = 2 if duplicate else 1
    attempts = max(derived_attempts, requested_attempts or 1)
    attempts = max(1, min(attempts, 10))
    return {
        "attempts": attempts,
        "attempt_origin": (
            "PROXY_FAULT" if fault_types & PROXY_FAULT_ORIGIN_FAULTS else "TEST_DRIVER"
        ),
        "same_idempotency_key": not duplicate or same_key_duplicate,
        "parent_attempt_links": True,
        "concurrent": bool(fault_types & CONCURRENT_FAULTS),
        "crash_after_backend_success": bool(fault_types & CRASH_AFTER_BACKEND_SUCCESS_FAULTS),
    }


def _item_reasons(item: CompiledFault, *, attempts: int, strategy: str | None) -> tuple[str, ...]:
    capability = item.capability
    if not capability.executable:
        reason = capability.reason or "unsupported fault type"
        message = f"{item.type} is not executable in the product run path: {reason}"
        return (message,)
    reasons: list[str] = []
    if capability.required_layer is not None and item.declared_layer != capability.required_layer:
        reasons.append(f"{item.type} requires layer={capability.required_layer}")
    if item.trigger not in capability.allowed_triggers:
        reasons.append(f"{item.type} cannot be executed with trigger {item.trigger!r}")
    if item.max_fires != 1:
        reasons.append("product fault execution supports max_fires=1")
    if item.attempt_targets:
        if item.type in BEHAVIOUR_FAULT_TYPES:
            reasons.append(f"attempt targeting is not supported for behaviour fault {item.type}")
        elif any(value > attempts for value in item.attempt_targets):
            reasons.append(f"{item.type} targets an attempt outside 1..{attempts}")
    if item.type == CLOSE_CLIENT_SSE and attempts != 1:
        reasons.append("close_client_sse requires a single scripted attempt")
    elif item.type in SIMULATED_FAULT_TYPES and attempts != 1 and strategy != BLIND_RETRY_STRATEGY:
        reasons.append(
            "delivery/commit faults require a single scripted attempt unless the "
            "blind-retry strategy is selected"
        )
    if item.type == CLOSE_CLIENT_SSE and not 0 <= item.at_ms <= 29_000:
        reasons.append("close_client_sse at_ms must be between 0 and 29000")
    return tuple(reasons)


def compile_fault_plan(
    fault_plan: Any,
    *,
    mode: CompileMode = "product",
    strategy: str | None = None,
    requested_attempts: int | None = None,
) -> CompiledFaultPlan:
    """Compile a fault plan for product execution, replay or dry-run preview.

    ``strategy`` and ``requested_attempts`` come from the Agent profile. The
    blind-retry strategy is the only supported strategy that may combine a
    proxy timeout with worker delivery/commit faults and run more than one
    scripted attempt.
    """

    if mode not in {"product", "replay", "dry_run"}:
        raise ValueError(f"unsupported compile mode: {mode}")
    if requested_attempts is not None and (
        isinstance(requested_attempts, bool)
        or not isinstance(requested_attempts, int)
        or requested_attempts < 1
        or requested_attempts > 10
    ):
        raise ValueError("requested_attempts must be an integer in 1..10")
    items, _ = _normalize_faults(fault_plan)
    fault_types = {item.type for item in items}
    attempt_plan = build_attempt_plan(fault_types, requested_attempts=requested_attempts)
    attempts = int(attempt_plan["attempts"])

    compiled_items: list[CompiledFault] = []
    for item in items:
        reasons = _item_reasons(item, attempts=attempts, strategy=strategy)
        compiled_items.append(
            CompiledFault(
                raw=item.raw,
                id=item.id,
                type=item.type,
                declared_layer=item.declared_layer,
                trigger=item.trigger,
                max_fires=item.max_fires,
                at_ms=item.at_ms,
                delay_ms=item.delay_ms,
                params=item.params,
                attempt_targets=item.attempt_targets,
                route=item.route,
                capability=item.capability,
                reasons=reasons,
            )
        )
    items = tuple(compiled_items)

    plan_reasons: list[str] = []
    proxy_items = [item for item in items if item.route == "proxy"]
    worker_items = [item for item in items if item.route == "worker"]
    if len(proxy_items) > 1:
        plan_reasons.append("only one proxy-layer fault is executable per run")
    close_items = [item for item in items if item.type == CLOSE_CLIENT_SSE]
    if close_items and len(items) > 1:
        plan_reasons.append(
            "close_client_sse must be the only fault in a run; use the provider "
            "profile for the detached commit window"
        )
    if strategy == BLIND_RETRY_STRATEGY:
        valid_retry_timeout = (
            len(proxy_items) == 1
            and proxy_items[0].type == RETURN_TIMEOUT
            and proxy_items[0].attempt_targets in {None, (1,)}
        )
        if not valid_retry_timeout:
            plan_reasons.append(
                "blind_retry_after_timeout requires exactly one "
                "return_timeout_to_client proxy fault targeting attempt 1"
            )
        if attempts != 2:
            plan_reasons.append("blind_retry_after_timeout requires exactly 2 attempts")
    if proxy_items and worker_items:
        # S-004 needs one client-facing timeout on attempt 1 while the worker
        # still drives the detached provider jobs and the eventual read-model
        # delay. Any other proxy/worker combination has no defined execution
        # semantics in the product path.
        blind_retry_combination = (
            mode in {"product", "dry_run"}
            and strategy == BLIND_RETRY_STRATEGY
            and len(proxy_items) == 1
            and proxy_items[0].type == RETURN_TIMEOUT
            and proxy_items[0].attempt_targets in {None, (1,)}
            and all(item.type in BLIND_RETRY_COMPANION_FAULTS for item in worker_items)
        )
        if not blind_retry_combination:
            plan_reasons.append(
                "proxy-layer faults can only be combined with worker faults under the "
                "blind-retry strategy (one return_timeout_to_client on attempt 1 plus "
                "detach_and_delay_commit/delay_visibility worker faults)"
            )
    if mode == "replay" and proxy_items:
        plan_reasons.append(
            "replay of proxy-layer faults is not supported by the direct replay path; "
            "create a new run to execute the proxy"
        )

    supported_items = [item.raw for item in items if item.type in SUPPORTED_PRODUCT_FAULTS]
    if supported_items:
        try:
            parse_fault_plan(supported_items)
        except ProductFaultPlanError as exc:
            plan_reasons.append(str(exc))

    compiled = CompiledFaultPlan(
        mode=mode,
        items=items,
        plan_reasons=tuple(dict.fromkeys(plan_reasons)),
        attempt_plan=attempt_plan,
    )
    if mode in {"product", "replay"} and not compiled.executable:
        raise FaultCompileError("; ".join(compiled.reasons), reasons=compiled.reasons)
    return compiled
