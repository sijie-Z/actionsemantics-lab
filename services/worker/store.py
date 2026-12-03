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


def _control_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is required")
    return url.replace("postgresql+psycopg://", "postgresql://")


class RunStore:
    """Small explicit-SQL wrapper for control-plane evidence."""

    def __init__(self, url: str | None = None) -> None:
        self.url = (url or _control_url()).replace("postgresql+psycopg://", "postgresql://")

    def _connect(self) -> psycopg.Connection[Any]:
        return psycopg.connect(self.url)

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
            cur.execute(
                "UPDATE control.runs SET state = 'RUNNING', started_at = now() WHERE id = %s",
                (run_id,),
            )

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
    ) -> str:
        execution_id = str(uuid.uuid4())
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
                "UPDATE control.runs SET state = %s, result = %s, finished_at = now() WHERE id = %s",
                (state, result, run_id),
            )

    def delta_effect_count(self, baseline: dict[str, Any], final: dict[str, Any]) -> int | None:
        """Final-minus-baseline only for authoritative, same-scope snapshots."""
        if baseline.get("confidence") == "UNKNOWN" or final.get("confidence") == "UNKNOWN":
            return None
        return int(final.get("effect_count", 0)) - int(baseline.get("effect_count", 0))

    def now(self) -> str:
        return datetime.now(UTC).isoformat()
