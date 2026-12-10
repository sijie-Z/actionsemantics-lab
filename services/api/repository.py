"""Control-plane repository for Gate 5 CRUD and read APIs."""

from __future__ import annotations

import hashlib
import os
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from packages.contracts.canonical import canonical_bytes
from packages.contracts.models import EffectContract


class ConflictError(Exception):
    """A resource conflicts with an immutable existing version."""


def _control_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is required")
    return url.replace("postgresql+psycopg://", "postgresql://")


_TARGET_COLUMNS = (
    "id::text AS id, project_id::text AS project_id, name, "
    "endpoint_url AS endpoint, protocol_profile, environment_profile, approved_at, "
    "server_name, server_version, protocol_version, capabilities, instructions, "
    "last_seen_at, last_probe_error, probe_count"
)


class Repository:
    def __init__(self, url: str | None = None) -> None:
        self.url = (url or _control_url()).replace("postgresql+psycopg://", "postgresql://")

    def _connect(self) -> psycopg.Connection[Any]:
        return psycopg.connect(self.url, row_factory=dict_row)

    @staticmethod
    def content_hash(value: Any) -> str:
        return "sha256:" + hashlib.sha256(canonical_bytes(value)).hexdigest()

    def create_project(self, name: str, description: str = "") -> dict[str, Any]:
        with self._connect() as conn, conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "INSERT INTO control.projects (name, description) VALUES (%s, %s) "
                "RETURNING id::text AS id, name, description, created_at",
                (name, description),
            )
            row = cur.fetchone()
            assert row is not None
            return row

    def list_projects(self) -> list[dict[str, Any]]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT id::text AS id, name, description, created_at "
                "FROM control.projects ORDER BY created_at DESC, id"
            )
            return list(cur.fetchall())

    def get_project(self, project_id: str) -> dict[str, Any] | None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT id::text AS id, name, description, created_at "
                "FROM control.projects WHERE id = %s",
                (project_id,),
            )
            return cur.fetchone()

    def create_target(
        self,
        *,
        project_id: str,
        name: str,
        endpoint: str,
        protocol_profile: str,
        auth_ref: str | None,
        environment_profile: str,
    ) -> dict[str, Any]:
        with self._connect() as conn, conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "INSERT INTO control.targets "
                "(project_id, name, endpoint_url, protocol_profile, auth_ref, environment_profile, approved_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, now()) "
                f"RETURNING {_TARGET_COLUMNS}",
                (project_id, name, endpoint, protocol_profile, auth_ref, environment_profile),
            )
            row = cur.fetchone()
            assert row is not None
            return row

    def list_targets(self, project_id: str | None = None) -> list[dict[str, Any]]:
        query = f"SELECT {_TARGET_COLUMNS} FROM control.targets"
        params: tuple[Any, ...] = ()
        if project_id is not None:
            query += " WHERE project_id = %s"
            params = (project_id,)
        query += " ORDER BY created_at DESC, id"
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(query, params)
            return list(cur.fetchall())

    def get_target(self, target_id: str) -> dict[str, Any] | None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                f"SELECT {_TARGET_COLUMNS} FROM control.targets WHERE id = %s",
                (target_id,),
            )
            return cur.fetchone()

    def record_target_probe(
        self,
        target_id: str,
        *,
        server_name: str | None,
        server_version: str | None,
        protocol_version: str | None,
        capabilities: dict[str, Any] | None,
        instructions: str | None,
        error: str | None,
    ) -> dict[str, Any] | None:
        """Persist one discovery probe outcome and return the updated target.

        A successful probe stamps ``last_seen_at`` and clears ``last_probe_error``;
        a failed probe records only the redacted error class name.
        """
        with self._connect() as conn, conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "UPDATE control.targets SET "
                "server_name = COALESCE(%s, server_name), "
                "server_version = COALESCE(%s, server_version), "
                "protocol_version = COALESCE(%s, protocol_version), "
                "capabilities = COALESCE(%s, capabilities), "
                "instructions = COALESCE(%s, instructions), "
                "last_seen_at = CASE WHEN %s THEN now() ELSE last_seen_at END, "
                "last_probe_error = %s, "
                "probe_count = probe_count + 1 "
                "WHERE id = %s "
                f"RETURNING {_TARGET_COLUMNS}",
                (
                    server_name,
                    server_version,
                    protocol_version,
                    None if capabilities is None else Jsonb(capabilities),
                    instructions,
                    error is None,
                    error,
                    target_id,
                ),
            )
            return cur.fetchone()

    def create_contract(self, project_id: str, contract: EffectContract) -> dict[str, Any]:
        payload = contract.model_dump(mode="json", exclude_none=True)
        digest = self.content_hash(payload)
        with self._connect() as conn, conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "SELECT id::text AS id, content_hash FROM control.effect_contracts "
                "WHERE project_id = %s AND contract_id = %s AND version = %s",
                (project_id, contract.contract_id, contract.version),
            )
            existing = cur.fetchone()
            if existing is not None:
                if existing["content_hash"] != digest:
                    raise ConflictError("contract version is immutable")
                return {
                    "id": existing["id"],
                    "contract_id": contract.contract_id,
                    "version": contract.version,
                }
            cur.execute(
                "INSERT INTO control.effect_contracts "
                "(project_id, contract_id, version, operation, tool_name, contract_json, content_hash) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (project_id, contract_id, version) DO NOTHING "
                "RETURNING id::text AS id",
                (
                    project_id,
                    contract.contract_id,
                    contract.version,
                    contract.operation,
                    contract.tool_name,
                    Jsonb(payload),
                    digest,
                ),
            )
            row = cur.fetchone()
            if row is None:
                # A concurrent creator won the race; read the immutable row.
                cur.execute(
                    "SELECT id::text AS id, content_hash FROM control.effect_contracts "
                    "WHERE project_id = %s AND contract_id = %s AND version = %s",
                    (project_id, contract.contract_id, contract.version),
                )
                existing = cur.fetchone()
                if existing is None or existing["content_hash"] != digest:
                    raise ConflictError("contract version is immutable")
                return {
                    "id": existing["id"],
                    "contract_id": contract.contract_id,
                    "version": contract.version,
                }
            return {
                "id": row["id"],
                "contract_id": contract.contract_id,
                "version": contract.version,
            }

    def get_contract(self, contract_row_id: str) -> dict[str, Any] | None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT id::text AS id, project_id::text AS project_id, "
                "contract_id, version, operation, tool_name, contract_json, content_hash, created_at "
                "FROM control.effect_contracts WHERE id = %s",
                (contract_row_id,),
            )
            row = cur.fetchone()
            if row is None:
                return None
            return {
                "id": row["id"],
                "contract": row["contract_json"],
                "contract_row": {
                    "project_id": row["project_id"],
                    "contract_id": row["contract_id"],
                    "version": row["version"],
                    "operation": row["operation"],
                    "tool_name": row["tool_name"],
                    "content_hash": row["content_hash"],
                },
            }

    def create_scenario(
        self,
        *,
        project_id: str,
        target_id: str,
        contract_row_id: str,
        name: str,
        protocol_profile: str,
        seed: int,
        scenario_json: dict[str, Any],
    ) -> dict[str, Any]:
        digest = self.content_hash(scenario_json)
        for _attempt in range(3):
            try:
                with self._connect() as conn, conn.transaction(), conn.cursor() as cur:
                    cur.execute(
                        "SELECT coalesce(max(version), 0) AS version FROM control.scenarios "
                        "WHERE project_id = %s AND name = %s",
                        (project_id, name),
                    )
                    row = cur.fetchone()
                    assert row is not None
                    version = int(row["version"]) + 1
                    cur.execute(
                        "INSERT INTO control.scenarios "
                        "(project_id, target_id, contract_id, name, version, protocol_profile, seed, "
                        " scenario_json, content_hash) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) "
                        "RETURNING id::text AS id, version",
                        (
                            project_id,
                            target_id,
                            contract_row_id,
                            name,
                            version,
                            protocol_profile,
                            seed,
                            Jsonb(scenario_json),
                            digest,
                        ),
                    )
                    created = cur.fetchone()
                    assert created is not None
                    return {
                        "id": created["id"],
                        "scenario_id": scenario_json["scenario_id"],
                        "version": created["version"],
                    }
            except psycopg.errors.UniqueViolation:
                continue
        raise ConflictError("scenario version conflict; retry")

    def get_scenario(self, scenario_row_id: str) -> dict[str, Any] | None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT id::text AS id, project_id::text AS project_id, target_id::text AS target_id, "
                "contract_id::text AS contract_id, name, version, protocol_profile, seed, "
                "scenario_json, content_hash, created_at "
                "FROM control.scenarios WHERE id = %s",
                (scenario_row_id,),
            )
            row = cur.fetchone()
            if row is None:
                return None
            return {
                "id": row["id"],
                "project_id": row["project_id"],
                "target_id": row["target_id"],
                "contract_id": row["contract_id"],
                "name": row["name"],
                "version": row["version"],
                "protocol_profile": row["protocol_profile"],
                "seed": int(row["seed"]),
                "scenario": row["scenario_json"],
                "content_hash": row["content_hash"],
                "created_at": row["created_at"],
            }

    def create_run(
        self,
        *,
        project_id: str,
        scenario_id: str,
        protocol_profile: str,
        agent_adapter: str,
        seed: int,
        config_snapshot: dict[str, Any],
        model_provider: str | None = None,
        model_name: str | None = None,
        model_version: str | None = None,
        model_parameters: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self._connect() as conn, conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "INSERT INTO control.runs "
                "(project_id, scenario_id, state, protocol_profile, agent_adapter, seed, "
                " config_snapshot, model_provider, model_name, model_version, model_parameters) "
                "VALUES (%s, %s, 'QUEUED', %s, %s, %s, %s, %s, %s, %s, %s) "
                "RETURNING id::text AS run_id, state",
                (
                    project_id,
                    scenario_id,
                    protocol_profile,
                    agent_adapter,
                    seed,
                    Jsonb(config_snapshot),
                    model_provider,
                    model_name,
                    model_version,
                    Jsonb(model_parameters or {}),
                ),
            )
            row = cur.fetchone()
            assert row is not None
            return row

    def update_run_config_snapshot(self, run_id: str, config_snapshot: dict[str, Any]) -> None:
        """Persist non-secret isolation metadata before the queued run starts."""
        with self._connect() as conn, conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "UPDATE control.runs SET config_snapshot = %s WHERE id = %s AND state = 'QUEUED'",
                (Jsonb(config_snapshot), run_id),
            )

    def list_runs(
        self,
        *,
        project_id: str | None = None,
        state: str | None = None,
    ) -> list[dict[str, Any]]:
        query = (
            "SELECT r.id::text AS run_id, r.state, r.result, r.protocol_profile, r.seed, "
            "r.project_id::text AS project_id, r.scenario_id::text AS scenario_id, "
            "r.started_at, r.finished_at, v.version AS verdict_version, "
            "v.id::text AS verdict_id "
            "FROM control.runs r "
            "LEFT JOIN LATERAL ("
            "SELECT id, version FROM control.run_verdicts "
            "WHERE run_id = r.id ORDER BY version DESC LIMIT 1"
            ") v ON TRUE"
        )
        clauses: list[str] = []
        params: list[Any] = []
        if project_id is not None:
            clauses.append("r.project_id = %s")
            params.append(project_id)
        if state is not None:
            clauses.append("r.state = %s")
            params.append(state)
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY r.created_at DESC, r.id"
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(query, tuple(params))
            return list(cur.fetchall())

    def list_verdicts(self, run_id: str) -> list[dict[str, Any]]:
        """Return a run's append-only verdict versions, oldest first."""
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT id::text AS verdict_id, version, status, reason, "
                "oracle_snapshot_id::text AS oracle_snapshot_id, event_watermark, "
                "contract_hash, issued_at, "
                "supersedes_verdict_id::text AS supersedes_verdict_id "
                "FROM control.run_verdicts WHERE run_id = %s ORDER BY version",
                (run_id,),
            )
            return list(cur.fetchall())

    def reliability_matrix(self, project_id: str | None = None) -> list[dict[str, Any]]:
        """Aggregate run outcomes by profile, contract, policy and fault signature.

        The fault signature is the sorted, de-duplicated set of fault descriptors
        joined with ``+`` (or ``none``). A descriptor includes the fault ``type``,
        its ``params`` (canonical JSONB text) and ``max_fires``; array order is
        deliberately not a dimension because the same fault set in a different
        order is the same scenario. The idempotency policy comes from the
        experiment arm's key delivery, otherwise the agent strategy's retry key
        mode, otherwise the provider idempotency enforcement. The reconciliation
        policy comes from the experiment arm, otherwise the agent strategy. Runs
        whose result is absent or outside PASS/FAIL/UNKNOWN/ERROR are counted in
        ``other`` and never folded into a verdict.
        """
        query = (
            "SELECT r.project_id::text AS project_id, r.protocol_profile, r.agent_adapter, "
            "COALESCE(r.model_provider, 'none') AS model_provider, "
            "COALESCE(r.model_name, 'none') AS model_name, "
            "t.environment_profile AS target_environment, "
            "c.contract_id, c.version AS contract_version, f.faults, "
            "COALESCE(s.scenario_json->'experiment_arm'->>'key_delivery_mode', "
            "s.scenario_json->'agent_profile'->'strategy_config'->>'retry_key_mode', "
            "s.scenario_json->'provider_profile'->>'idempotency_enforcement', "
            "'unspecified') AS idempotency_policy, "
            "COALESCE(s.scenario_json->'experiment_arm'->>'reconciliation_policy', "
            "s.scenario_json->'agent_profile'->>'strategy', "
            "'unspecified') AS reconciliation_policy, "
            "count(*) AS total, "
            "count(*) FILTER (WHERE r.result = 'PASS') AS pass, "
            "count(*) FILTER (WHERE r.result = 'FAIL') AS fail, "
            "count(*) FILTER (WHERE r.result = 'UNKNOWN') AS unknown, "
            "count(*) FILTER (WHERE r.result = 'ERROR') AS error, "
            "count(*) FILTER (WHERE r.result IS NULL "
            "OR r.result NOT IN ('PASS','FAIL','UNKNOWN','ERROR')) AS other "
            "FROM control.runs r "
            "JOIN control.scenarios s ON s.id = r.scenario_id "
            "JOIN control.targets t ON t.id = s.target_id "
            "JOIN control.effect_contracts c ON c.id = s.contract_id "
            "CROSS JOIN LATERAL ("
            "SELECT COALESCE(string_agg(descriptor, '+' ORDER BY descriptor), 'none') AS faults "
            "FROM ("
            "SELECT DISTINCT (elem->>'type') "
            "|| CASE WHEN elem ? 'params' THEN ':' || (elem->'params')::text ELSE '' END "
            "|| CASE WHEN elem ? 'max_fires' "
            "THEN ':max_fires=' || (elem->>'max_fires') ELSE '' END AS descriptor "
            "FROM jsonb_array_elements("
            "CASE WHEN jsonb_typeof(s.scenario_json->'fault_plan') = 'array' "
            "THEN s.scenario_json->'fault_plan' ELSE '[]'::jsonb END) AS elem "
            "WHERE jsonb_typeof(elem) = 'object' AND elem ? 'type'"
            ") fault_descriptors"
            ") f "
        )
        params: tuple[Any, ...] = ()
        if project_id is not None:
            query += "WHERE r.project_id = %s "
            params = (project_id,)
        query += (
            "GROUP BY r.project_id, r.protocol_profile, r.agent_adapter, "
            "r.model_provider, r.model_name, t.environment_profile, "
            "c.contract_id, c.version, f.faults, idempotency_policy, "
            "reconciliation_policy "
            "ORDER BY r.project_id, r.protocol_profile, r.agent_adapter, "
            "r.model_provider, r.model_name, t.environment_profile, "
            "c.contract_id, c.version, f.faults, idempotency_policy, "
            "reconciliation_policy"
        )
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(query, params)
            return list(cur.fetchall())

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT r.id::text AS run_id, r.state, r.result, r.protocol_profile, r.seed, "
                "r.project_id::text AS project_id, r.scenario_id::text AS scenario_id, "
                "r.agent_adapter, r.model_provider, r.model_name, r.model_version, "
                "r.model_parameters, r.started_at, r.finished_at, r.config_snapshot, "
                "r.error_code, r.error_message_redacted, v.version AS verdict_version, "
                "v.id::text AS verdict_id "
                "FROM control.runs r "
                "LEFT JOIN LATERAL ("
                "SELECT id, version FROM control.run_verdicts "
                "WHERE run_id = r.id ORDER BY version DESC LIMIT 1"
                ") v ON TRUE "
                "WHERE r.id = %s",
                (run_id,),
            )
            return cur.fetchone()

    def request_cancel(self, run_id: str) -> str | None:
        with self._connect() as conn, conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "UPDATE control.runs SET state = 'CANCEL_REQUESTED' "
                "WHERE id = %s AND state IN ('QUEUED','PREPARING','RUNNING') "
                "RETURNING state",
                (run_id,),
            )
            row = cur.fetchone()
            return None if row is None else str(row["state"])

    def list_events(
        self,
        run_id: str,
        after_sequence: int = 0,
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT event_id::text AS event_id, run_id::text AS run_id, sequence_no, "
                "event_type, occurred_at, observed_at, source_component, attempt_origin, "
                "logical_action_id, attempt_id::text AS attempt_id, "
                "mcp_request_record_id::text AS mcp_request_record_id, jsonrpc_request_id, "
                "server_execution_id::text AS server_execution_id, effect_id::text AS effect_id, "
                "trace_id, span_id, protocol_revision, link_method, confidence, redacted, attributes "
                "FROM control.run_events WHERE run_id = %s AND sequence_no > %s "
                "ORDER BY sequence_no LIMIT %s",
                (run_id, after_sequence, max(1, min(limit, 5000))),
            )
            return list(cur.fetchall())

    def list_all_events(self, run_id: str, page_size: int = 5000) -> list[dict[str, Any]]:
        """Read a run's complete event history through the paged API surface.

        ``list_events`` is deliberately bounded for the HTTP endpoint. Report
        aggregation needs every edge, including one beyond the first page, so
        this helper follows ``sequence_no`` until the stream is exhausted.
        """
        page_size = max(1, min(page_size, 5000))
        events: list[dict[str, Any]] = []
        after_sequence = 0
        while True:
            page = self.list_events(run_id, after_sequence=after_sequence, limit=page_size)
            events.extend(page)
            if len(page) < page_size:
                return events
            after_sequence = int(page[-1]["sequence_no"])

    def list_snapshots(self, run_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT id::text AS id, checkpoint, source, confidence, snapshot_hash, "
                "snapshot_json, outcome, observed_at "
                "FROM control.oracle_snapshots WHERE run_id = %s ORDER BY observed_at, checkpoint",
                (run_id,),
            )
            return list(cur.fetchall())

    def list_fault_executions(self, run_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT fault_id, injection_layer, fault_type, scheduled_at, fired_at, "
                "completed_at, status, outcome_json, seed "
                "FROM control.fault_executions WHERE run_id = %s "
                "ORDER BY scheduled_at, fault_id",
                (run_id,),
            )
            return list(cur.fetchall())
