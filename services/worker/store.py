"""Append-only run store and ID lineage for Gate 4.

Uses the control-plane role only. Evidence rows are insert-only; the store
never updates or deletes run events or snapshots.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Collection
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from services.runtime.component_evidence import verify_component_token

DEFAULT_RUN_STALE_SECONDS = 300
TERMINAL_RUN_STATES = frozenset({"COMPLETED", "FAILED", "ERROR", "CANCELLED", "UNKNOWN"})
DEFAULT_MCP_TERMINAL_GRACE_SECONDS = 60


def _mcp_terminal_grace_seconds() -> int:
    raw = os.environ.get("ASL_MCP_CAPABILITY_TERMINAL_GRACE_SECONDS", "").strip()
    if not raw:
        return DEFAULT_MCP_TERMINAL_GRACE_SECONDS
    try:
        value = int(raw)
    except ValueError:
        return DEFAULT_MCP_TERMINAL_GRACE_SECONDS
    return max(0, min(value, 3600))


RECOVERABLE_RUN_STATES = ("QUEUED", "PREPARING", "RUNNING", "CANCEL_REQUESTED", "FINALIZING")
RECOVERY_CONNECT_TIMEOUT_SECONDS = 5

ACTION_STATUS_BY_OUTCOME = {
    "COMMITTED": "COMMITTED",
    "IN_FLIGHT": "IN_FLIGHT",
    "PENDING_VISIBILITY": "PENDING_VISIBILITY",
    "FAILED_CONFIRMED": "FAILED_CONFIRMED",
    "CANCELLED_BEFORE_COMMIT": "CANCELLED_BEFORE_COMMIT",
    "UNKNOWN": "UNKNOWN",
}


def _authoritative_final_snapshot_exists(cur: psycopg.Cursor[Any], run_id: str) -> bool:
    cur.execute(
        "SELECT 1 FROM control.oracle_snapshots "
        "WHERE run_id = %s AND checkpoint = 'final' "
        "AND outcome IN ('NOT_DISPATCHED','COMMITTED','FAILED_CONFIRMED','CANCELLED_BEFORE_COMMIT') "
        "AND confidence IN ('HIGH','MEDIUM') "
        "AND COALESCE(snapshot_json->>'link_method', 'UNKNOWN') IN ('EXPLICIT','CONTRACT') "
        "LIMIT 1",
        (run_id,),
    )
    return cur.fetchone() is not None


def _append_event_in_transaction(
    cur: psycopg.Cursor[Any],
    run_id: str,
    sequence_no: int,
    event_type: str,
    attributes: dict[str, Any],
) -> None:
    cur.execute(
        "INSERT INTO control.run_events "
        "(run_id, sequence_no, event_type, occurred_at, observed_at, source_component, "
        " attempt_origin, link_method, confidence, redacted, attributes) "
        "VALUES (%s, %s, %s, now(), now(), 'orchestrator', 'UNKNOWN', 'UNKNOWN', "
        " 'UNKNOWN', TRUE, %s)",
        (run_id, sequence_no, event_type, Jsonb(attributes)),
    )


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
        occurred_at: datetime | None = None,
        client_event_id: str | None = None,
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
                " protocol_revision, link_method, confidence, redacted, client_event_id, attributes) "
                "VALUES (%s, %s, %s, COALESCE(%s, now()), now(), %s, %s, %s, %s, %s, %s, %s, %s, "
                " %s, %s, %s, %s, %s, TRUE, %s, %s) RETURNING event_id",
                (
                    run_id,
                    sequence_no,
                    event_type,
                    occurred_at,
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
                    client_event_id,
                    Jsonb(attributes or {}),
                ),
            )
            event_row = cur.fetchone()
            assert event_row is not None
            event_id = event_row[0]
        return {"event_id": str(event_id), "sequence_no": sequence_no}

    def append_component_event(
        self,
        run_id: str,
        *,
        event_type: str,
        source_component: str,
        client_event_id: str | None = None,
        occurred_at: datetime | None = None,
        **attributes: Any,
    ) -> dict[str, Any]:
        """Append producer evidence idempotently.

        When ``client_event_id`` is present, a retry returns the original event
        instead of appending a duplicate. The unique index on
        ``(run_id, source_component, client_event_id)`` is the final race guard.
        """
        if client_event_id:
            with self._connect() as conn, conn.cursor() as cur:
                cur.execute(
                    "SELECT event_id, sequence_no FROM control.run_events "
                    "WHERE run_id = %s AND source_component = %s AND client_event_id = %s",
                    (run_id, source_component, client_event_id),
                )
                existing = cur.fetchone()
            if existing is not None:
                return {
                    "event_id": str(existing[0]),
                    "sequence_no": existing[1],
                    "duplicate": True,
                }
        try:
            event = self.append_event(
                run_id,
                event_type=event_type,
                source_component=source_component,
                client_event_id=client_event_id,
                occurred_at=occurred_at,
                **attributes,
            )
        except psycopg.errors.UniqueViolation:
            if not client_event_id:
                raise
            with self._connect() as conn, conn.cursor() as cur:
                cur.execute(
                    "SELECT event_id, sequence_no FROM control.run_events "
                    "WHERE run_id = %s AND source_component = %s AND client_event_id = %s",
                    (run_id, source_component, client_event_id),
                )
                existing = cur.fetchone()
            if existing is None:
                raise
            return {
                "event_id": str(existing[0]),
                "sequence_no": existing[1],
                "duplicate": True,
            }
        return {**event, "duplicate": False}

    def find_mcp_request_id(self, run_id: str, jsonrpc_request_id: str | int | None) -> str | None:
        """Resolve the worker's MCP request record for a JSON-RPC id."""
        if jsonrpc_request_id is None:
            return None
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT r.id::text FROM control.mcp_requests r "
                "JOIN control.attempts a ON a.id = r.attempt_id "
                "JOIN control.logical_actions la ON la.id = a.logical_action_id "
                "WHERE la.run_id = %s AND r.jsonrpc_request_id = %s "
                "ORDER BY r.request_started_at DESC LIMIT 1",
                (run_id, Jsonb(jsonrpc_request_id)),
            )
            row = cur.fetchone()
            return row[0] if row else None

    def mcp_request_exists(self, run_id: str, request_id: str) -> bool:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT 1 FROM control.mcp_requests r "
                "JOIN control.attempts a ON a.id = r.attempt_id "
                "JOIN control.logical_actions la ON la.id = a.logical_action_id "
                "WHERE r.id = %s AND la.run_id = %s",
                (request_id, run_id),
            )
            return cur.fetchone() is not None

    def logical_action_exists(self, run_id: str, action_id: str) -> bool:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT 1 FROM control.logical_actions WHERE id = %s AND run_id = %s",
                (action_id, run_id),
            )
            return cur.fetchone() is not None

    def latest_logical_action_id(self, run_id: str) -> str | None:
        """Return the run's most recent logical action, if one was created."""

        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT id FROM control.logical_actions WHERE run_id = %s "
                "ORDER BY created_at DESC, id DESC LIMIT 1",
                (run_id,),
            )
            row = cur.fetchone()
        return None if row is None else str(row[0])

    def attempt_exists(self, run_id: str, attempt_id: str) -> bool:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT 1 FROM control.attempts a "
                "JOIN control.logical_actions la ON la.id = a.logical_action_id "
                "WHERE a.id = %s AND la.run_id = %s",
                (attempt_id, run_id),
            )
            return cur.fetchone() is not None

    def event_exists(
        self,
        run_id: str,
        event_types: Collection[str],
        *,
        source_component: str | None = None,
        attempt_id: str | None = None,
    ) -> bool:
        if not event_types:
            return False
        sql = "SELECT 1 FROM control.run_events WHERE run_id = %s AND event_type = ANY(%s)"
        params: list[Any] = [run_id, list(event_types)]
        if source_component is not None:
            sql += " AND source_component = %s"
            params.append(source_component)
        if attempt_id is not None:
            sql += " AND attempt_id = %s"
            params.append(attempt_id)
        sql += " LIMIT 1"
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchone() is not None

    def latest_event_attributes(
        self,
        run_id: str,
        event_types: Collection[str],
        *,
        source_component: str | None = None,
    ) -> dict[str, Any] | None:
        """Return the latest matching event's attributes, or None.

        Used where the verdict depends on what a producer observed, not only on
        the event's presence (for example, whether a provider cancel found a
        committed job).
        """

        if not event_types:
            return None
        sql = "SELECT attributes FROM control.run_events WHERE run_id = %s AND event_type = ANY(%s)"
        params: list[Any] = [run_id, list(event_types)]
        if source_component is not None:
            sql += " AND source_component = %s"
            params.append(source_component)
        sql += " ORDER BY sequence_no DESC LIMIT 1"
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(sql, params)
            row = cur.fetchone()
        if row is None:
            return None
        attributes = row[0]
        return attributes if isinstance(attributes, dict) else {}

    def create_component_capability(
        self,
        run_id: str,
        *,
        producer: str,
        token_hash: str,
        expires_at: datetime,
    ) -> None:
        with self._connect() as conn, conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "INSERT INTO control.component_capabilities "
                "(run_id, producer, token_hash, expires_at) VALUES (%s, %s, %s, %s) "
                "ON CONFLICT (run_id, producer) DO UPDATE SET "
                "token_hash = EXCLUDED.token_hash, expires_at = EXCLUDED.expires_at, "
                "created_at = now()",
                (run_id, producer, token_hash, expires_at),
            )

    def validate_component_capability(self, run_id: str, producer: str, token: str) -> bool:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT c.token_hash, r.state, r.finished_at "
                "FROM control.component_capabilities c "
                "JOIN control.runs r ON r.id = c.run_id "
                "WHERE c.run_id = %s AND c.producer = %s AND c.expires_at > now() "
                "AND c.revoked_at IS NULL",
                (run_id, producer),
            )
            row = cur.fetchone()
        if row is None:
            return False
        token_hash, state, finished_at = row
        if not verify_component_token(token, token_hash):
            return False
        if producer == "mcp_server" and state in TERMINAL_RUN_STATES and finished_at is not None:
            # The target server holds this capability. Do not let it append
            # evidence long after the run is finalized; keep a short grace
            # window for the response/cancellation race.
            grace = _mcp_terminal_grace_seconds()
            if finished_at < datetime.now(UTC) - timedelta(seconds=grace):
                return False
        return True

    def revoke_component_capabilities(
        self,
        run_id: str,
        *,
        producers: list[str],
        revoked_by: str,
        reason: str,
    ) -> dict[str, Any]:
        """Revoke unrevoked capabilities for a run and append one audit event each.

        The update and the events share one transaction: either the capability is
        revoked with its audit trail or neither changes. Token hashes are never
        returned or placed in the event.
        """

        if not producers:
            raise ValueError("producers is required")
        revoked: list[dict[str, Any]] = []
        with self._connect() as conn, conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "UPDATE control.component_capabilities SET revoked_at = now(), "
                "revoked_by = %s, revoked_reason = %s "
                "WHERE run_id = %s AND producer = ANY(%s) AND revoked_at IS NULL "
                "RETURNING producer, revoked_at",
                (revoked_by, reason, run_id, producers),
            )
            revoked = [
                {"producer": producer, "revoked_at": revoked_at.isoformat()}
                for producer, revoked_at in cur.fetchall()
            ]
            for item in revoked:
                cur.execute(
                    "UPDATE control.runs SET last_sequence = last_sequence + 1 "
                    "WHERE id = %s RETURNING last_sequence",
                    (run_id,),
                )
                sequence_row = cur.fetchone()
                assert sequence_row is not None
                _append_event_in_transaction(
                    cur,
                    run_id,
                    int(sequence_row[0]),
                    "security.component_capability.revoked",
                    {
                        "producer": item["producer"],
                        "revoked_by": revoked_by,
                        "reason": reason,
                        "revoked_at": item["revoked_at"],
                    },
                )
            cur.execute(
                "SELECT producer, revoked_at FROM control.component_capabilities "
                "WHERE run_id = %s AND producer = ANY(%s) ORDER BY producer",
                (run_id, producers),
            )
            existing = {producer: revoked_at for producer, revoked_at in cur.fetchall()}
        revoked_producers = {item["producer"] for item in revoked}
        return {
            "revoked": revoked,
            "already_revoked": [
                {"producer": producer, "revoked_at": revoked_at.isoformat()}
                for producer, revoked_at in existing.items()
                if producer not in revoked_producers and revoked_at is not None
            ],
            "missing": [producer for producer in producers if producer not in existing],
        }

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
            if checkpoint != "baseline":
                mapped_status = ACTION_STATUS_BY_OUTCOME.get(
                    str(snapshot.get("outcome") or "UNKNOWN")
                )
                if mapped_status is not None:
                    cur.execute(
                        "UPDATE control.logical_actions SET status = %s, updated_at = now() "
                        "WHERE id = %s",
                        (mapped_status, logical_action_id),
                    )
        return snapshot_id

    def schedule_fault_executions(
        self,
        run_id: str,
        faults: list[dict[str, Any]],
        *,
        seed: int,
    ) -> list[str]:
        """Insert one SCHEDULED ledger row per executable fault.

        The unique ``(run_id, fault_id)`` index makes this idempotent. A
        ``proxy.fault.scheduled`` event is appended only for rows this call
        actually inserted, so replaying a worker job cannot duplicate the
        schedule evidence.
        """

        inserted: list[dict[str, Any]] = []
        with self._connect() as conn, conn.transaction(), conn.cursor() as cur:
            for fault in faults:
                cur.execute(
                    "INSERT INTO control.fault_executions "
                    "(run_id, fault_id, injection_layer, fault_type, scheduled_at, "
                    " seed, status, outcome_json) "
                    "VALUES (%s, %s, %s, %s, now(), %s, 'SCHEDULED', %s) "
                    "ON CONFLICT (run_id, fault_id) DO NOTHING "
                    "RETURNING id",
                    (
                        run_id,
                        str(fault["fault_id"]),
                        str(fault["injection_layer"]),
                        str(fault["fault_type"]),
                        seed,
                        Jsonb(
                            {
                                "route": fault.get("route"),
                                "trigger": fault.get("trigger"),
                                "max_fires": fault.get("max_fires", 1),
                            }
                        ),
                    ),
                )
                if cur.fetchone() is not None:
                    inserted.append(fault)

        for fault in inserted:
            self.append_event(
                run_id,
                event_type="proxy.fault.scheduled",
                source_component="fault_scheduler",
                attempt_origin=(
                    str(fault.get("attempt_origin"))
                    if fault.get("attempt_origin")
                    else ("PROXY_FAULT" if fault.get("route") == "proxy" else "TEST_DRIVER")
                ),
                link_method="EXPLICIT",
                confidence="HIGH",
                attributes={
                    "fault_id": str(fault["fault_id"]),
                    "fault_type": str(fault["fault_type"]),
                    "injection_layer": fault.get("injection_layer"),
                    "route": fault.get("route"),
                    "trigger": fault.get("trigger"),
                    "max_fires": fault.get("max_fires", 1),
                    "seed": seed,
                },
            )
        return [str(fault["fault_id"]) for fault in inserted]

    def claim_fault_execution(
        self,
        run_id: str,
        *,
        fault_id: str,
        injection_layer: str,
        fault_type: str,
        trigger: str,
        attempt_no: int | None,
        trigger_observed: bool,
        route: str = "worker",
    ) -> bool:
        """Atomically move a fault from SCHEDULED to FIRED.

        Returns ``False`` when the fault already fired or completed. The
        worker must not inject or append a second fired event in that case.
        Direct worker calls without a prior schedule insert the row here.
        """

        outcome = {
            "route": route,
            "trigger": trigger,
            "attempt_no": attempt_no,
            "trigger_observed": trigger_observed,
        }
        with self._connect() as conn, conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "INSERT INTO control.fault_executions "
                "(run_id, fault_id, injection_layer, fault_type, scheduled_at, fired_at, "
                " seed, status, outcome_json) "
                "VALUES (%s, %s, %s, %s, now(), now(), "
                " COALESCE((SELECT seed FROM control.runs WHERE id = %s), 0), "
                " 'FIRED', %s) "
                "ON CONFLICT (run_id, fault_id) DO UPDATE "
                "SET status = 'FIRED', "
                " fired_at = COALESCE(control.fault_executions.fired_at, now()), "
                " outcome_json = control.fault_executions.outcome_json || EXCLUDED.outcome_json "
                "WHERE control.fault_executions.status = 'SCHEDULED' "
                "RETURNING id",
                (
                    run_id,
                    fault_id,
                    injection_layer,
                    fault_type,
                    run_id,
                    Jsonb(outcome),
                ),
            )
            return cur.fetchone() is not None

    def complete_fault_execution(
        self,
        run_id: str,
        fault_id: str,
        *,
        outcome: dict[str, Any],
    ) -> None:
        """Mark a fired fault complete and merge its outcome evidence."""

        with self._connect() as conn, conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "UPDATE control.fault_executions "
                "SET status = 'COMPLETED', completed_at = now(), "
                " fired_at = COALESCE(fired_at, now()), "
                " outcome_json = outcome_json || %s "
                "WHERE run_id = %s AND fault_id = %s",
                (Jsonb(outcome), run_id, fault_id),
            )

    def skip_fault_execution(
        self,
        run_id: str,
        fault_id: str,
        *,
        outcome: dict[str, Any],
    ) -> None:
        """Mark a scheduled fault skipped because its trigger was not observed."""

        with self._connect() as conn, conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "UPDATE control.fault_executions "
                "SET status = 'SKIPPED', completed_at = now(), "
                " outcome_json = outcome_json || %s "
                "WHERE run_id = %s AND fault_id = %s "
                "AND status = 'SCHEDULED'",
                (Jsonb(outcome), run_id, fault_id),
            )

    def finalize_run(
        self,
        run_id: str,
        *,
        state: str,
        result: str | None,
        reason: str = "finalize",
        error_code: str | None = None,
    ) -> str | None:
        """Write a terminal state and append one immutable verdict version.

        ``control.runs.result`` is a projection of the latest verdict row.
        Reconciliation and recovery therefore append a new version instead of
        rewriting history. A PASS without an authoritative final Oracle snapshot
        is downgraded to UNKNOWN and a correction event is appended in the same
        transaction.
        """
        requested_result = result
        effective_result = result or "UNKNOWN"
        with self._connect() as conn, conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "SELECT state, last_sequence FROM control.runs WHERE id = %s FOR UPDATE",
                (run_id,),
            )
            row = cur.fetchone()
            if row is None:
                return None
            current_state = str(row[0])
            watermark = int(row[1])
            if current_state == "CANCELLED" and state != "CANCELLED":
                return None
            if current_state == "COMPLETED" and state != "COMPLETED":
                return None

            if effective_result == "PASS" and not _authoritative_final_snapshot_exists(cur, run_id):
                effective_result = "UNKNOWN"
                watermark += 1
                # Advance the run watermark before the append: the database
                # trigger requires every event row to match it, and the row is
                # already locked by SELECT ... FOR UPDATE.
                cur.execute(
                    "UPDATE control.runs SET last_sequence = %s WHERE id = %s",
                    (watermark, run_id),
                )
                _append_event_in_transaction(
                    cur,
                    run_id,
                    watermark,
                    "custom.run.verdict_downgraded",
                    {
                        "requested_result": requested_result,
                        "effective_result": effective_result,
                        "reason": "PASS requires an authoritative final Oracle snapshot",
                    },
                )

            cur.execute(
                "SELECT id::text AS id FROM control.run_verdicts "
                "WHERE run_id = %s ORDER BY version DESC LIMIT 1",
                (run_id,),
            )
            previous = cur.fetchone()
            supersedes_verdict_id = previous[0] if previous else None
            cur.execute(
                "SELECT COALESCE(MAX(version), 0) + 1 FROM control.run_verdicts WHERE run_id = %s",
                (run_id,),
            )
            version_row = cur.fetchone()
            assert version_row is not None
            version = int(version_row[0])

            cur.execute(
                "SELECT id::text AS id FROM control.oracle_snapshots "
                "WHERE run_id = %s AND checkpoint = 'final' "
                "ORDER BY observed_at DESC, id DESC LIMIT 1",
                (run_id,),
            )
            snapshot_row = cur.fetchone()
            oracle_snapshot_id = snapshot_row[0] if snapshot_row else None

            cur.execute(
                "SELECT c.content_hash FROM control.scenarios s "
                "JOIN control.effect_contracts c ON c.id = s.contract_id "
                "JOIN control.runs r ON r.scenario_id = s.id "
                "WHERE r.id = %s",
                (run_id,),
            )
            contract_row = cur.fetchone()
            contract_hash = contract_row[0] if contract_row else None

            cur.execute(
                "INSERT INTO control.run_verdicts "
                "(run_id, version, status, reason, oracle_snapshot_id, "
                " event_watermark, contract_hash, issued_at, supersedes_verdict_id) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, now(), %s)",
                (
                    run_id,
                    version,
                    effective_result,
                    reason,
                    oracle_snapshot_id,
                    watermark,
                    contract_hash,
                    supersedes_verdict_id,
                ),
            )
            cur.execute(
                "UPDATE control.runs SET state = %s, result = %s, error_code = %s, "
                "finished_at = COALESCE(finished_at, now()), last_sequence = %s "
                "WHERE id = %s",
                (state, effective_result, error_code, watermark, run_id),
            )
        return effective_result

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
                    "SELECT COALESCE(MAX(version), 0) + 1 FROM control.run_verdicts "
                    "WHERE run_id = %s",
                    (run_id,),
                )
                verdict_row = cur.fetchone()
                assert verdict_row is not None
                cur.execute(
                    "INSERT INTO control.run_verdicts "
                    "(run_id, version, status, reason, event_watermark) "
                    "VALUES (%s, %s, %s, 'worker_recovery', %s)",
                    (run_id, int(verdict_row[0]), recovered_result, sequence_no),
                )
                cur.execute(
                    "UPDATE control.runs SET state = %s, result = %s, error_code = %s, "
                    "finished_at = now() WHERE id = %s",
                    (
                        recovered_state,
                        recovered_result,
                        "WORKER_LOST" if recovered_state == "ERROR" else None,
                        run_id,
                    ),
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
