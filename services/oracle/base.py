"""Oracle adapter interface and shared snapshot safety helpers (P1 / FR-044).

The Oracle is an independent, read-only evidence source. Adapters implement the
same small protocol so the worker can use the default PostgreSQL reader or an
optional local HTTP oracle without changing verdict semantics.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Any, Protocol, runtime_checkable

REQUIRED_SNAPSHOT_KEYS = frozenset(
    {
        "outcome",
        "confidence",
        "effect_count",
        "total_amount_minor",
        "observed_at",
        "evidence_source",
        "query_version",
    }
)

KNOWN_OUTCOMES = frozenset(
    {
        "COMMITTED",
        "IN_FLIGHT",
        "CANCELLED_BEFORE_COMMIT",
        "FAILED_CONFIRMED",
        "NOT_DISPATCHED",
        "PENDING_VISIBILITY",
        "UNKNOWN",
    }
)

KNOWN_CONFIDENCES = frozenset({"HIGH", "MEDIUM", "LOW", "UNKNOWN"})


@runtime_checkable
class OracleAdapter(Protocol):
    """Read-only Oracle evidence adapter."""

    query_version: str

    def snapshot(
        self,
        refund_case_id: str,
        *,
        run_id: str | None = None,
        order_id: str | None = None,
    ) -> dict[str, Any]:
        """Return the scoped read-only snapshot for a refund case."""
        ...


class SnapshotValidationError(ValueError):
    """Raised when an adapter response does not match the snapshot contract."""


def validate_snapshot_payload(payload: Any) -> None:
    """Validate the minimum Oracle snapshot contract.

    Only shape and type are enforced here. Adapters must not infer PASS/FAIL
    from missing or malformed data; they return a safe UNKNOWN snapshot instead.
    """
    if not isinstance(payload, dict):
        raise SnapshotValidationError("Oracle snapshot must be a JSON object")
    missing = sorted(REQUIRED_SNAPSHOT_KEYS.difference(payload))
    if missing:
        raise SnapshotValidationError(
            "Oracle snapshot is missing required key(s): " + ", ".join(missing)
        )
    for key in ("outcome", "confidence", "observed_at", "evidence_source", "query_version"):
        value = payload[key]
        if not isinstance(value, str) or not value.strip():
            raise SnapshotValidationError(f"Oracle snapshot {key} must be a non-empty string")
    if payload["outcome"] not in KNOWN_OUTCOMES:
        raise SnapshotValidationError("Oracle snapshot outcome is not a known value")
    if payload["confidence"] not in KNOWN_CONFIDENCES:
        raise SnapshotValidationError("Oracle snapshot confidence is not a known value")
    for key in ("effect_count", "total_amount_minor"):
        value = payload[key]
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise SnapshotValidationError(f"Oracle snapshot {key} must be a non-negative integer")


def snapshot_digest(snapshot: dict[str, Any]) -> str:
    """Return the canonical SHA-256 digest of snapshot fields."""
    canonical = json.dumps(snapshot, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def with_snapshot_hash(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of ``snapshot`` with a recomputed ``snapshot_hash``."""
    payload = {key: value for key, value in snapshot.items() if key != "snapshot_hash"}
    payload["snapshot_hash"] = snapshot_digest(payload)
    return payload


def unknown_snapshot(
    refund_case_id: str,
    *,
    evidence_source: str,
    query_version: str,
    run_id: str | None = None,
    order_id: str | None = None,
    error_code: str | None = None,
    error_class: str | None = None,
    http_status: int | None = None,
) -> dict[str, Any]:
    """Build a safe UNKNOWN snapshot for unavailable or malformed evidence.

    The snapshot never invents effects or asserts PASS/FAIL: ``effect_count`` and
    ``total_amount_minor`` are zero and both outcome and confidence are UNKNOWN.
    """
    snapshot: dict[str, Any] = {
        "snapshot_id": str(uuid.uuid4()),
        "refund_case_id": refund_case_id,
        "run_id": run_id,
        "order_id": order_id,
        "scope": {
            "refund_case_id": refund_case_id,
            "order_id": order_id,
            "run_id": run_id,
        },
        "outcome": "UNKNOWN",
        "confidence": "UNKNOWN",
        "evidence_source": evidence_source,
        "query_version": query_version,
        "observed_at": datetime.now(UTC).isoformat(),
        "link_method": "UNKNOWN",
        "effect_count": 0,
        "total_amount_minor": 0,
        "currency": None,
        "effects": [],
        "jobs": [],
        "refund_case_exists": None,
        "read_model_visible_status": None,
        "read_model_visible_effect_count": None,
        "coverage": {
            "scope": "run" if run_id is not None else "case",
            "complete": None,
            "scoped_effect_count": 0,
            "unscoped_effect_count": None,
            "unscoped_job_count": None,
            "foreign_run_effect_count": None,
            "foreign_run_job_count": None,
            "reason": "oracle_unavailable",
        },
        "visibility": {
            "status": "UNKNOWN",
            "read_model_status": None,
            "read_model_visible_effect_count": None,
            "read_model_visible_amount_minor": None,
            "ledger_effect_count": 0,
        },
    }
    if error_code is not None:
        snapshot["error_code"] = error_code
    if error_class is not None:
        snapshot["error_class"] = error_class
    if http_status is not None:
        snapshot["http_status"] = http_status
    return with_snapshot_hash(snapshot)
