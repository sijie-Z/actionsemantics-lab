"""Append-only run store and ID lineage for Gate 4.

Uses the control-plane role only. Evidence rows are insert-only; the store
never updates or deletes run events or snapshots.
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

DEFAULT_RUN_STALE_SECONDS = 300
RECOVERABLE_RUN_STATES = ("QUEUED", "PREPARING", "RUNNING", "CANCEL_REQUESTED", "FINALIZING")
RECOVERY_CONNECT_TIMEOUT_SECONDS = 5


def _control_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is required")
    return url.replace("postgresql+psycopg://", "postgresql://")


def _resolve_stale_seconds(stale_after_seconds: int | None) -> int:
    if stale_after_seconds is not None:
        return max(0, int(stale_after_seconds))
    raw = os.environ.get("ASL_RUN_STALE_SECONDS")
    if not raw:
        return DEFAULT_RUN_STALE_SECONDS
    try:
        return max(0, int(raw))
    except ValueError:
        return DEFAULT_RUN_STALE_SECONDS


class RunStore:
    """Small explicit-SQL wrapper for control-plane evidence."""

    def __init__(self, url: str | None = None) -> None:
        self.url = (url or _control_url()).replace("postgresql+psycopg://", "postgresql://")

    def _connect(self, *, connect_timeout: int | None = None) -> psycopg.Connection[Any]:
        if connect_timeout is None:
            return psycopg.connect(self.url)
        return psycopg.connect(self.url, connect_timeout=connect_timeout)

    def create_fixture_run(
        self,
        *,
        protocol_profile: str = "mcp-http-2026-07-28",
        seed: int = 7102026,
        name: str | None = None,
    ) -> dict[str, str]:
        suffix = uuid.uuid4().hex[:12]
        project_name = name or f"gate4-{suffix}"
        with self._connect() as conn, conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "INSERT INTO control.projects (name) VALUES (%s) RETURNING id",
                (project_name,),
            )
            row = cur.fetchone()
            assert row is not None
            project_id = row[0]
            cur.execute(
                "INSERT INTO control.targets "
                "(project_id, name, endpoint_url, protocol_profile) "
                "VALUES (%s, %s, %s, %s) RETURNING id",
                (project_id, f"target-{suffix}", "http://127.0.0.1:1/mcp", protocol_profile),
            )
            row = cur.fetchone()
            assert row is not None
            target_id = row[0]
            cur.execute(
                "INSERT INTO control.effect_contracts "
                "(project_id, contract_id, version, operation, tool_name, contract_json, content_hash) "
                "VALUES (%s, %s, 1, 'refund', 'issue_refund', %s, %s) RETURNING id",
                (project_id, f"contract-{suffix}", Jsonb({}), f"hash-{suffix}"),
            )
            row = cur.fetchone()
            assert row is not None
            contract_id = row[0]
            cur.execute(
                "INSERT INTO control.scenarios "
                "(project_id, target_id, contract_id, name, protocol_profile, seed, "
                " scenario_json, content_hash) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
                (
                    project_id,
                    target_id,
                    contract_id,
                    f"scenario-{suffix}",
                    protocol_profile,
                    seed,
                    Jsonb({"name": f"scenario-{suffix}"}),
                    f"scenario-hash-{suffix}",
                ),
            )
            row = cur.fetchone()
            assert row is not None
            scenario_id = row[0]
            cur.execute(
                "INSERT INTO control.runs "
                "(project_id, scenario_id, state, protocol_profile, agent_adapter, seed) "
                "VALUES (%s, %s, 'QUEUED', %s, 'scripted', %s) RETURNING id",
                (project_id, scenario_id, protocol_profile, seed),
            )
            row = cur.fetchone()
            assert row is not None
            run_id = row[0]
        return {
            "project_id": str(project_id),
            "scenario_id": str(scenario_id),
            "run_id": str(run_id),
        }

    def start_run(self, run_id: str) -> None:
        with self._connect() as conn, conn.transaction(), conn.cursor() as cur:
            # Only a still-QUEUED run may transition to RUNNING. A cancellation
            # requested before the worker starts must not be overwritten.
            cur.execute(
                "UPDATE control.runs SET state = 'RUNNING', started_at = now() "
                "WHERE id = %s AND state = 'QUEUED'",
                (run_id,),
            )

    def request_cancel(self, run_id: str) -> str | None:
        with self._connect() as conn, conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "UPDATE control.runs SET state = 'CANCEL_REQUESTED' "
                "WHERE id = %s AND state IN ('QUEUED','PREPARING','RUNNING') "
                "RETURNING state",
                (run_id,),
            )
            row = cur.fetchone()
        return None if row is None else str(row[0])

    def get_run_state(self, run_id: str) -> tuple[str, str | None]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT state, result FROM control.runs WHERE id = %s", (run_id,))
            row = cur.fetchone()
        if row is None:
            raise KeyError(run_id)
        return str(row[0]), (None if row[1] is None else str(row[1]))

    def cancel_requested(self, run_id: str) -> bool:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT state FROM control.runs WHERE id = %s", (run_id,))
            row = cur.fetchone()
        return bool(row and row[0] == "CANCEL_REQUESTED")

    def create_logical_action(
        self,
        run_id: str,
        *,
        operation: str = "refund",
        business_identity: dict[str, Any] | None = None,
    ) -> str:
        action_id = f"la-{uuid.uuid4()}"
        with self._connect() as conn, conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "INSERT INTO control.logical_actions "
                "(id, run_id, operation, business_identity, status) "
                "VALUES (%s, %s, %s, %s, 'CREATED')",
                (action_id, run_id, operation, Jsonb(business_identity or {})),
            )
        return action_id

    def create_attempt(
        self,
        logical_action_id: str,
        *,
        attempt_no: int,
        attempt_origin: str = "AGENT",
        parent_attempt_id: str | None = None,
    ) -> str:
        attempt_id = str(uuid.uuid4())
        with self._connect() as conn, conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "INSERT INTO control.attempts "
                "(id, logical_action_id, attempt_no, status, attempt_origin, parent_attempt_id) "
                "VALUES (%s, %s, %s, 'DISPATCHED', %s, %s)",
                (attempt_id, logical_action_id, attempt_no, attempt_origin, parent_attempt_id),
            )
        return attempt_id

    def record_request(
        self,
        attempt_id: str,
        *,
        jsonrpc_request_id: str | int | None,
        method: str,
        tool_name: str | None,
        protocol_profile: str,
    ) -> str:
        request_id = str(uuid.uuid4())
        jsonrpc_json = Jsonb(jsonrpc_request_id) if jsonrpc_request_id is not None else None
        with self._connect() as conn, conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "INSERT INTO control.mcp_requests "
                "(id, attempt_id, protocol_profile, jsonrpc_request_id, method, tool_name) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (
                    request_id,
                    attempt_id,
                    protocol_profile,
                    jsonrpc_json,
                    method,
                    tool_name,
                ),
            )
        return request_id

    def record_execution(
        self,
        mcp_request_record_id: str,
        *,
        component_name: str,
        phase: str,
        execution_id: str | None = None,
    ) -> str:
        """Persist a server handler execution.

        ``execution_id`` must be the ID generated by the reference server so
        the event and the server's tool response carry the same identifier.
        If omitted, a local control-plane surrogate is generated for callers
        that cannot supply one.
        """
        execution_id = execution_id or str(uuid.uuid4())
        with self._connect() as conn, conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "INSERT INTO control.server_executions "
                "(id, mcp_request_record_id, component_name, phase) "
                "VALUES (%s, %s, %s, %s)",
                (execution_id, mcp_request_record_id, component_name, phase),
            )
        return execution_id

    def append_event(
        self,
        run_id: str,
        *,
        event_type: str,
        source_component: str,
        attempt_origin: str = "UNKNOWN",
        link_method: str = "UNKNOWN",
        confidence: str = "UNKNOWN",
        logical_action_id: str | None = None,
        attempt_id: str | None = None,
        mcp_request_record_id: str | None = None,
        jsonrpc_request_id: str | int | None = None,
        server_execution_id: str | None = None,
        effect_id: str | None = None,
        trace_id: str | None = None,
        span_id: str | None = None,
        protocol_revision: str | None = None,
        attributes: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self._connect() as conn, conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "UPDATE control.runs SET last_sequence = last_sequence + 1 "
                "WHERE id = %s RETURNING last_sequence",
                (run_id,),
            )
            row = cur.fetchone()
            assert row is not None
            sequence_no = row[0]
            jsonrpc_json = Jsonb(jsonrpc_request_id) if jsonrpc_request_id is not None else None
            cur.execute(
                "INSERT INTO control.run_events "
                "(run_id, sequence_no, event_type, occurred_at, observed_at, source_component, "
                " attempt_origin, logical_action_id, attempt_id, mcp_request_record_id, "
                " jsonrpc_request_id, server_execution_id, effect_id, trace_id, span_id, "
                " protocol_revision, link_method, confidence, redacted, attributes) "
                "VALUES (%s, %s, %s, now(), now(), %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, "
                " %s, %s, %s, TRUE, %s) RETURNING event_id",
                (
                    run_id,
                    sequence_no,
                    event_type,
                    source_component,
                    attempt_origin,
                    logical_action_id,
                    attempt_id,
                    mcp_request_record_id,
                    jsonrpc_json,
                    server_execution_id,
                    effect_id,
                    trace_id,
                    span_id,
                    protocol_revision,
                    link_method,
                    confidence,
                    Jsonb(attributes or {}),
                ),
            )
            event_row = cur.fetchone()
            assert event_row is not None
            event_id = event_row[0]
        return {"event_id": str(event_id), "sequence_no": sequence_no}

    def record_snapshot(
        self,
        run_id: str,
        *,
        logical_action_id: str,
        checkpoint: str,
        snapshot: dict[str, Any],
    ) -> str:
        snapshot_id = str(uuid.uuid4())
        with self._connect() as conn, conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "INSERT INTO control.oracle_snapshots "
                "(id, run_id, logical_action_id, checkpoint, source, confidence, "
                " snapshot_hash, snapshot_json, outcome) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    snapshot_id,
                    run_id,
                    logical_action_id,
                    checkpoint,
                    snapshot.get("evidence_source", "provider.refund_effects"),
                    snapshot.get("confidence", "UNKNOWN"),
                    snapshot.get("snapshot_hash"),
                    Jsonb(snapshot),
                    snapshot.get("outcome", "UNKNOWN"),
                ),
            )
        return snapshot_id

    def finalize_run(self, run_id: str, *, state: str, result: str | None) -> None:
        with self._connect() as conn, conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "UPDATE control.runs SET state = %s, result = %s, finished_at = now() "
                "WHERE id = %s AND state <> 'CANCELLED'",
                (state, result, run_id),
            )

    def recover_orphaned_runs(self, stale_after_seconds: int | None = None) -> list[dict[str, Any]]:
        """Mark runs abandoned by a dead worker as ERROR/UNKNOWN.

        A run is orphaned when it is still in a non-terminal active state but its
        last activity (``started_at``, falling back to ``created_at``) is older
        than ``stale_after_seconds`` (default ``ASL_RUN_STALE_SECONDS`` or 300).

        Evidence stays append-only: one ``run.recovered`` event is inserted for
        each run before the terminal state is written. Row locks make concurrent
        or repeated calls idempotent; terminal runs are never touched and a
        second call returns an empty list.
        """
        threshold = _resolve_stale_seconds(stale_after_seconds)
        recovered: list[dict[str, Any]] = []
        with (
            self._connect(connect_timeout=RECOVERY_CONNECT_TIMEOUT_SECONDS) as conn,
            conn.transaction(),
            conn.cursor() as cur,
        ):
            cur.execute(
                "SELECT id, state, last_sequence, COALESCE(started_at, created_at) "
                "FROM control.runs "
                "WHERE state = ANY(%s::text[]) "
                "AND COALESCE(started_at, created_at) < now() - (%s * interval '1 second') "
                "ORDER BY created_at, id "
                "FOR UPDATE SKIP LOCKED",
                (list(RECOVERABLE_RUN_STATES), threshold),
            )
            for run_id, previous_state, last_sequence, last_activity_at in cur.fetchall():
                sequence_no = int(last_sequence) + 1
                cur.execute(
                    "UPDATE control.runs SET last_sequence = %s WHERE id = %s",
                    (sequence_no, run_id),
                )
                cur.execute(
                    "INSERT INTO control.run_events "
                    "(run_id, sequence_no, event_type, occurred_at, observed_at, "
                    " source_component, attempt_origin, link_method, confidence, redacted, "
                    " attributes) "
                    "VALUES (%s, %s, 'run.recovered', now(), now(), 'orchestrator', "
                    " 'UNKNOWN', 'UNKNOWN', 'UNKNOWN', TRUE, %s)",
                    (
                        run_id,
                        sequence_no,
                        Jsonb(
                            {
                                "reason": "worker_restart",
                                "previous_state": previous_state,
                                "stale_after_seconds": threshold,
                                "last_activity_at": last_activity_at.isoformat(),
                            }
                        ),
                    ),
                )
                recovered_state = "CANCELLED" if previous_state == "CANCEL_REQUESTED" else "ERROR"
                recovered_result = "CANCELLED" if recovered_state == "CANCELLED" else "UNKNOWN"
                cur.execute(
                    "UPDATE control.runs SET state = %s, result = %s, "
                    "finished_at = now() WHERE id = %s",
                    (recovered_state, recovered_result, run_id),
                )
                recovered.append(
                    {
                        "run_id": str(run_id),
                        "previous_state": previous_state,
                        "sequence_no": sequence_no,
                    }
                )
        return recovered

    def delta_effect_count(self, baseline: dict[str, Any], final: dict[str, Any]) -> int | None:
        """Final-minus-baseline only for authoritative, same-scope snapshots."""
        if baseline.get("confidence") == "UNKNOWN" or final.get("confidence") == "UNKNOWN":
            return None
        return int(final.get("effect_count", 0)) - int(baseline.get("effect_count", 0))

    def now(self) -> str:
        return datetime.now(UTC).isoformat()
