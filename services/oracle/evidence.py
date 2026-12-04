"""Oracle producer-evidence plumbing.

The component that executes the scoped query owns the evidence. In Compose that
is the isolated Oracle service; in host/postgres mode it is the in-process
reader. The HTTP adapter carries the run-scoped evidence channel as request
headers, never in the snapshot payload or a log line.
"""

from __future__ import annotations

from collections.abc import Callable
from contextvars import ContextVar
from typing import Any

OracleEvidenceChannel = tuple[str, str]

_ORACLE_EVIDENCE_CHANNEL: ContextVar[OracleEvidenceChannel | None] = ContextVar(
    "oracle_evidence_channel", default=None
)

EmitOracleEvidence = Callable[[str, dict[str, Any], dict[str, Any]], None]


def set_oracle_evidence_channel(url: str | None, token: str | None) -> object:
    channel = (url, token) if url and token else None
    return _ORACLE_EVIDENCE_CHANNEL.set(channel)


def reset_oracle_evidence_channel(token: object) -> None:
    _ORACLE_EVIDENCE_CHANNEL.reset(token)  # type: ignore[arg-type]


def get_oracle_evidence_channel() -> OracleEvidenceChannel | None:
    return _ORACLE_EVIDENCE_CHANNEL.get()


def _snapshot_attributes(snapshot: dict[str, Any]) -> dict[str, Any]:
    return {
        "snapshot_id": snapshot.get("snapshot_id"),
        "snapshot_hash": snapshot.get("snapshot_hash"),
        "refund_case_id": snapshot.get("refund_case_id"),
        "outcome": snapshot.get("outcome"),
        "confidence": snapshot.get("confidence"),
        "evidence_source": snapshot.get("evidence_source"),
        "query_version": snapshot.get("query_version"),
        "effect_count": snapshot.get("effect_count"),
        "total_amount_minor": snapshot.get("total_amount_minor"),
        "coverage": snapshot.get("coverage"),
        "visibility": snapshot.get("visibility"),
    }


class OracleEvidenceAdapter:
    """Wrap an Oracle adapter and emit producer evidence after each query.

    The wrapper skips emission when the remote service already reported that it
    appended the events, and when the snapshot is an adapter-level error (the
    Oracle did not execute a scoped query, so it must not claim it did).
    """

    adapter_name = "oracle_evidence"
    query_version = "oracle-evidence-v1"

    def __init__(self, adapter: Any, emit: EmitOracleEvidence) -> None:
        self._adapter = adapter
        self._emit = emit
        self.query_version = str(getattr(adapter, "query_version", self.query_version))

    def snapshot(
        self,
        refund_case_id: str,
        *,
        run_id: str | None = None,
        order_id: str | None = None,
    ) -> dict[str, Any]:
        snapshot = self._adapter.snapshot(
            refund_case_id,
            run_id=run_id,
            order_id=order_id,
        )
        producer_evidence = snapshot.get("producer_evidence")
        if isinstance(producer_evidence, dict) and producer_evidence.get("status") in {
            "appended",
            "duplicate",
        }:
            return snapshot
        if snapshot.get("error_code") or str(snapshot.get("evidence_source", "")).endswith(
            ".error"
        ):
            return snapshot
        attributes = _snapshot_attributes(snapshot)
        self._emit("oracle.snapshot.completed", snapshot, attributes)
        self._emit(
            "oracle.outcome.classified",
            snapshot,
            {
                "outcome": snapshot.get("outcome"),
                "confidence": snapshot.get("confidence"),
                "link_method": snapshot.get("link_method"),
                "evidence_level": snapshot.get("confidence"),
            },
        )
        return snapshot
