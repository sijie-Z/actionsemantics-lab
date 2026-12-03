"""Deterministic fault scheduling helpers for Gate 2.

The scheduler is intentionally small: faults fire on named event gates, respect
`max_fires`, and preserve a stable order for simultaneous matches. A fixed seed
is recorded in the plan fingerprint so a run can be reproduced.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ScheduledFault:
    id: str
    layer: str
    type: str
    trigger: str
    at_ms: int = 0
    delay_ms: int = 0
    max_fires: int = 1
    params: dict[str, Any] = field(default_factory=dict)
    fires: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "layer": self.layer,
            "type": self.type,
            "trigger": self.trigger,
            "at_ms": self.at_ms,
            "delay_ms": self.delay_ms,
            "max_fires": self.max_fires,
            "params": self.params,
        }


class DeterministicScheduler:
    """Event-gated, seeded fault scheduler."""

    def __init__(self, plan: list[dict[str, Any]], seed: int) -> None:
        self.seed = seed
        self.faults = [
            ScheduledFault(
                id=str(item["id"]),
                layer=str(item["layer"]),
                type=str(item["type"]),
                trigger=str(item["trigger"]),
                at_ms=int(item.get("at_ms", 0)),
                delay_ms=int(item.get("delay_ms", 0)),
                max_fires=int(item.get("max_fires", 1)),
                params=dict(item.get("params", {})),
            )
            for item in plan
        ]
        if len({fault.id for fault in self.faults}) != len(self.faults):
            raise ValueError("duplicate fault id")
        if any(fault.max_fires < 1 for fault in self.faults):
            raise ValueError("max_fires must be >= 1")

    def on_event(self, event: str) -> list[ScheduledFault]:
        matched = [
            fault
            for fault in self.faults
            if fault.trigger == event and fault.fires < fault.max_fires
        ]
        matched.sort(key=lambda fault: (fault.at_ms, fault.id))
        for fault in matched:
            fault.fires += 1
        return matched

    def fingerprint(self) -> str:
        payload = {
            "seed": self.seed,
            "faults": [fault.as_dict() for fault in self.faults],
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
