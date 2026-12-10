"""Controlled Scenario fault-plan support for the product run path.

The product worker can execute a deliberately small subset of the fault
catalogue without a protocol proxy:

* ``drop_before_forward`` skips the MCP call entirely;
* ``return_timeout_to_client`` / ``drop_response_after_commit`` call MCP and
  then record that the local caller did not retain the response;
* ``detach_and_delay_commit`` and ``delay_visibility`` are test-only hooks
  passed through MCP to the synthetic Payment Simulator.

Everything else is either handled by the existing duplicate/concurrent/crash
attempt planner or is not executable in this controlled subset. Unsupported
fault types and unsupported combinations must fail the run as ERROR/UNKNOWN
instead of being silently ignored.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

DROP_BEFORE_FORWARD = "drop_before_forward"
RETURN_TIMEOUT = "return_timeout_to_client"
DROP_RESPONSE = "drop_response_after_commit"
CLOSE_CLIENT_SSE = "close_client_sse"
DETACH_AND_DELAY_COMMIT = "detach_and_delay_commit"
DELAY_VISIBILITY = "delay_visibility"

SIMULATED_FAULT_TYPES = frozenset(
    {
        DROP_BEFORE_FORWARD,
        RETURN_TIMEOUT,
        DROP_RESPONSE,
        CLOSE_CLIENT_SSE,
        DETACH_AND_DELAY_COMMIT,
        DELAY_VISIBILITY,
    }
)

BEHAVIOUR_FAULT_TYPES = frozenset(
    {
        "duplicate_logical_attempt_same_key",
        "duplicate_delivery",
        "concurrent_attempt",
        "concurrent_duplicate_requests",
        "retry_with_new_idempotency_key",
        "retry_with_changed_effect_payload",
        "crash_after_backend_success_before_response_record",
    }
)

PROXY_FAULT_TYPES = frozenset(
    {
        DROP_BEFORE_FORWARD,
        RETURN_TIMEOUT,
        DROP_RESPONSE,
    }
)

TERMINAL_ORACLE_OUTCOMES = frozenset(
    {
        "COMMITTED",
        "FAILED_CONFIRMED",
        "CANCELLED_BEFORE_COMMIT",
        "NOT_DISPATCHED",
    }
)


class ProductFaultPlanError(ValueError):
    """The Scenario fault/observation plan cannot be executed as supplied."""


@dataclass(frozen=True)
class ObservationWindow:
    """Observation offsets measured from the moment the MCP call completes."""

    checkpoints_ms: tuple[int, ...] = ()
    final_deadline_ms: int = 15000
    unknown_if_deadline_exceeded: bool = True
    enabled: bool = False


@dataclass(frozen=True)
class SimulatedFaults:
    """At most one fault of each executable type for one attempt."""

    drop_before_forward: dict[str, Any] | None = None
    return_timeout_to_client: dict[str, Any] | None = None
    drop_response_after_commit: dict[str, Any] | None = None
    close_client_sse: dict[str, Any] | None = None
    detach_and_delay_commit: dict[str, Any] | None = None
    delay_visibility: dict[str, Any] | None = None

    @property
    def needs_observation_polling(self) -> bool:
        return self.detach_and_delay_commit is not None or self.delay_visibility is not None

    @property
    def has_response_loss(self) -> bool:
        return (
            self.return_timeout_to_client is not None or self.drop_response_after_commit is not None
        )

    @property
    def response_loss_fault(self) -> dict[str, Any] | None:
        return self.return_timeout_to_client or self.drop_response_after_commit

    @property
    def has_any(self) -> bool:
        return any(
            fault is not None
            for fault in (
                self.drop_before_forward,
                self.return_timeout_to_client,
                self.drop_response_after_commit,
                self.close_client_sse,
                self.detach_and_delay_commit,
                self.delay_visibility,
            )
        )


@dataclass(frozen=True)
class ProductFaultPlan:
    items: tuple[dict[str, Any], ...] = field(default_factory=tuple)

    @property
    def source_types(self) -> tuple[str, ...]:
        return tuple(str(item["type"]) for item in self.items)

    @property
    def source_fault_ids(self) -> tuple[str, ...]:
        return tuple(_fault_id(item) for item in self.items)

    def for_attempt(self, attempt_no: int) -> SimulatedFaults:
        selected: dict[str, dict[str, Any]] = {}
        for fault in self.items:
            fault_type = str(fault["type"])
            if fault_type in SIMULATED_FAULT_TYPES and _fault_targets_attempt(fault, attempt_no):
                selected.setdefault(fault_type, fault)
        return SimulatedFaults(
            drop_before_forward=selected.get(DROP_BEFORE_FORWARD),
            return_timeout_to_client=selected.get(RETURN_TIMEOUT),
            drop_response_after_commit=selected.get(DROP_RESPONSE),
            close_client_sse=selected.get(CLOSE_CLIENT_SSE),
            detach_and_delay_commit=selected.get(DETACH_AND_DELAY_COMMIT),
            delay_visibility=selected.get(DELAY_VISIBILITY),
        )


def _fault_id(fault: dict[str, Any]) -> str:
    return str(fault.get("id") or fault.get("type") or "unknown-fault")


def _fault_target_attempts(fault: dict[str, Any]) -> set[int] | None:
    """Return explicit target attempt numbers, or ``None`` for every attempt."""

    params = fault.get("params")
    if not isinstance(params, dict):
        return None
    if "attempt_no" in params:
        try:
            return {int(params["attempt_no"])}
        except (TypeError, ValueError):
            return set()
    if "attempt_numbers" in params:
        values = params["attempt_numbers"]
        if not isinstance(values, list):
            return set()
        targets: set[int] = set()
        for value in values:
            try:
                targets.add(int(value))
            except (TypeError, ValueError):
                continue
        return targets
    return None


def _fault_targets_attempt(fault: dict[str, Any], attempt_no: int) -> bool:
    targets = _fault_target_attempts(fault)
    return targets is None or attempt_no in targets


def _validate_duplicate_faults(
    by_type: dict[str, list[dict[str, Any]]],
) -> None:
    for fault_type, candidates in by_type.items():
        if len(candidates) <= 1:
            continue
        seen: set[int] = set()
        for candidate in candidates:
            targets = _fault_target_attempts(candidate)
            if targets is None:
                raise ProductFaultPlanError(f"multiple {fault_type} faults target the same attempt")
            if seen & targets:
                raise ProductFaultPlanError(f"multiple {fault_type} faults target the same attempt")
            seen |= targets


def parse_fault_plan(fault_plan: list[dict[str, Any]] | None) -> ProductFaultPlan:
    """Validate and split an executable product fault plan."""

    items: list[dict[str, Any]] = []
    for index, raw in enumerate(fault_plan or []):
        if not isinstance(raw, dict):
            raise ProductFaultPlanError(f"fault_plan[{index}] is not an object")
        fault_type = str(raw.get("type") or "")
        if fault_type not in SIMULATED_FAULT_TYPES | BEHAVIOUR_FAULT_TYPES:
            raise ProductFaultPlanError(f"unsupported fault type: {fault_type or '<missing>'}")
        if not raw.get("id"):
            raise ProductFaultPlanError(f"fault_plan[{index}] is missing an id")
        if not raw.get("layer"):
            raise ProductFaultPlanError(f"fault_plan[{index}] is missing a layer")
        if not raw.get("trigger"):
            raise ProductFaultPlanError(f"fault_plan[{index}] is missing a trigger")
        items.append(dict(raw))

    fault_ids = [str(item["id"]) for item in items]
    if len(fault_ids) != len(set(fault_ids)):
        raise ProductFaultPlanError("fault_plan contains duplicate fault ids")

    simulated = [item for item in items if str(item["type"]) in SIMULATED_FAULT_TYPES]
    behaviour = [item for item in items if str(item["type"]) in BEHAVIOUR_FAULT_TYPES]

    if simulated and behaviour:
        types = ", ".join(sorted({str(item["type"]) for item in simulated + behaviour}))
        raise ProductFaultPlanError(
            "fault combination mixes delivery/commit faults with attempt-plan "
            f"faults and is not executable: {types}"
        )

    by_type: dict[str, list[dict[str, Any]]] = {}
    for item in simulated:
        by_type.setdefault(str(item["type"]), []).append(item)

    if DROP_BEFORE_FORWARD in by_type and len(simulated) > len(by_type[DROP_BEFORE_FORWARD]):
        raise ProductFaultPlanError(
            "drop_before_forward cannot be combined with another executable fault"
        )
    if RETURN_TIMEOUT in by_type and DROP_RESPONSE in by_type:
        raise ProductFaultPlanError(
            "return_timeout_to_client and drop_response_after_commit are mutually exclusive"
        )
    _validate_duplicate_faults(by_type)
    return ProductFaultPlan(items=tuple(items))


def normalize_observation(observation: dict[str, Any] | None) -> dict[str, Any]:
    """Return the one canonical observation object used everywhere.

    Checkpoints are sorted and deduplicated once, at the API boundary, so the
    stored Scenario, its content hash, the run config snapshot, the replay
    manifest and the executor all see the same values.

    ``unknown_if_deadline_exceeded`` is not a user choice: an observation
    window that ends without an authoritative terminal outcome must yield
    UNKNOWN. Rejecting ``false`` keeps the flag from looking like a way to
    relax that invariant.
    """

    if observation is None:
        return {
            "oracle_checkpoints_ms": [],
            "final_deadline_ms": 15000,
            "unknown_if_deadline_exceeded": True,
        }
    if not isinstance(observation, dict):
        raise ProductFaultPlanError("observation must be an object")
    raw_checkpoints = observation.get("oracle_checkpoints_ms", [])
    if not isinstance(raw_checkpoints, list):
        raise ProductFaultPlanError("observation.oracle_checkpoints_ms must be an array")
    checkpoints: set[int] = set()
    for value in raw_checkpoints:
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ProductFaultPlanError(
                "observation.oracle_checkpoints_ms must contain non-negative integers"
            )
        checkpoints.add(value)
    raw_deadline = observation.get("final_deadline_ms", 15000)
    if isinstance(raw_deadline, bool) or not isinstance(raw_deadline, int) or raw_deadline < 1:
        raise ProductFaultPlanError("observation.final_deadline_ms must be a positive integer")
    raw_unknown = observation.get("unknown_if_deadline_exceeded", True)
    if raw_unknown is not True:
        raise ProductFaultPlanError(
            "observation.unknown_if_deadline_exceeded must be true: "
            "an exceeded observation deadline yields UNKNOWN"
        )
    return {
        "oracle_checkpoints_ms": sorted(checkpoints),
        "final_deadline_ms": raw_deadline,
        "unknown_if_deadline_exceeded": True,
    }


def parse_observation(observation: dict[str, Any] | None) -> ObservationWindow:
    if observation is None:
        return ObservationWindow(enabled=False)
    normalized = normalize_observation(observation)
    return ObservationWindow(
        checkpoints_ms=tuple(normalized["oracle_checkpoints_ms"]),
        final_deadline_ms=normalized["final_deadline_ms"],
        unknown_if_deadline_exceeded=True,
        enabled=True,
    )


def fault_delay_ms(fault: dict[str, Any]) -> int:
    """Return the fault's induced delay, preferring ``delay_ms`` over ``at_ms``."""

    raw_params = fault.get("params")
    params: dict[str, Any] = raw_params if isinstance(raw_params, dict) else {}
    sources: tuple[dict[str, Any], ...] = (fault, params)
    for source in sources:
        if "delay_ms" in source:
            try:
                return max(0, int(source["delay_ms"]))
            except (TypeError, ValueError):
                break
    if "at_ms" in fault:
        try:
            return max(0, int(fault["at_ms"]))
        except (TypeError, ValueError):
            pass
    for key in ("commit_delay_ms", "read_model_delay_ms"):
        if key in params:
            try:
                return max(0, int(params[key]))
            except (TypeError, ValueError):
                break
    return 0
