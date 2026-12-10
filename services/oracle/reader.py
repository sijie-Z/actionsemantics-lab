"""Independent read-only Effect Oracle (Gate 1).

Reads the provider ledger and approved business projection through the
`asl_oracle_login` role. Explicit column lists only: the role has column-level
grants and must not use SELECT *.
"""

from __future__ import annotations

import hashlib
import json
import os
import uuid
from datetime import UTC, datetime
from typing import Any

import psycopg

from services.oracle.base import unknown_snapshot
from services.runtime.run_db import database_name_for_run, database_url_for_run, profile_enabled


def _oracle_url(run_id: str | None = None) -> str:
    url = os.environ.get("ORACLE_DATABASE_URL")
    if not url:
        raise RuntimeError("ORACLE_DATABASE_URL is required")
    return database_url_for_run(url, run_id)


def _oracle_provider_url(run_id: str | None = None) -> str:
    url = os.environ.get("ORACLE_PROVIDER_DATABASE_URL") or os.environ.get("ORACLE_DATABASE_URL")
    if not url:
        raise RuntimeError("ORACLE_DATABASE_URL is required")
    return database_url_for_run(url, run_id)


class OracleReader:
    """Scoped, read-only Oracle for synthetic refund cases."""

    query_version = "oracle-refund-v2"

    def snapshot(
        self,
        refund_case_id: str,
        *,
        run_id: str | None = None,
        order_id: str | None = None,
    ) -> dict[str, Any]:
        """Return a read-only snapshot scoped to one case/order/run.

        When ``run_id`` is provided, provider jobs and effects are filtered to
        that control-plane run. ``order_id`` is an additional business-entity
        fence; a mismatch returns UNKNOWN rather than reading another order's
        effects.
        """
        if profile_enabled() and database_name_for_run(run_id) is None:
            return unknown_snapshot(
                refund_case_id,
                run_id=None,
                order_id=order_id,
                evidence_source="oracle.run_scope",
                query_version=self.query_version,
                error_code="RUN_DB_REQUIRED",
            )
        with psycopg.connect(_oracle_url(run_id)) as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT refund_case_id, order_id FROM business.refund_cases "
                "WHERE refund_case_id = %s",
                (refund_case_id,),
            )
            case_row = cur.fetchone()
            if order_id is not None and case_row is not None and case_row[1] != order_id:
                return unknown_snapshot(
                    refund_case_id,
                    run_id=run_id,
                    order_id=order_id,
                    evidence_source="oracle.scope",
                    query_version=self.query_version,
                    error_code="ORACLE_SCOPE_MISMATCH",
                )

        # Provider data may live on a separate PostgreSQL instance. The
        # read-model projection is written by the Payment Simulator, so it is
        # read on the provider connection as well.
        with psycopg.connect(_oracle_provider_url(run_id)) as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT effect_id, refund_case_id, order_id, provider_payment_id, "
                "amount_minor, currency, provider_scope, provider_operation_id, run_id, committed_at "
                "FROM provider.refund_effects WHERE refund_case_id = %s "
                "AND (%s::text IS NULL OR order_id = %s) "
                "AND (%s::text IS NULL OR run_id = %s) "
                "ORDER BY committed_at",
                (refund_case_id, order_id, order_id, run_id, run_id),
            )
            effect_rows = cur.fetchall()
            cur.execute(
                "SELECT provider_operation_id, refund_case_id, order_id, provider_payment_id, "
                "amount_minor, currency, run_id, state, accepted_at, scheduled_commit_at, "
                "completed_at, completed_effect_id "
                "FROM provider.refund_jobs WHERE refund_case_id = %s "
                "AND (%s::text IS NULL OR order_id = %s) "
                "AND (%s::text IS NULL OR run_id = %s) "
                "ORDER BY accepted_at",
                (refund_case_id, order_id, order_id, run_id, run_id),
            )
            job_rows = cur.fetchall()
            cur.execute(
                "SELECT visible_effect_count, visible_amount_minor, visible_status "
                "FROM business.refund_read_model WHERE refund_case_id = %s",
                (refund_case_id,),
            )
            read_model_row = cur.fetchone()

            unscoped_effects = 0
            unscoped_jobs = 0
            foreign_effects = 0
            foreign_jobs = 0
            if run_id is not None:
                # Rows without a run attribution may belong to this run but
                # cannot be proven to. Count them so coverage is fail-closed.
                cur.execute(
                    "SELECT "
                    "count(effect_id) FILTER (WHERE run_id IS NULL), "
                    "count(effect_id) FILTER (WHERE run_id IS NOT NULL AND run_id <> %s) "
                    "FROM provider.refund_effects "
                    "WHERE refund_case_id = %s AND (%s::text IS NULL OR order_id = %s)",
                    (run_id, refund_case_id, order_id, order_id),
                )
                coverage_row = cur.fetchone()
                assert coverage_row is not None
                unscoped_effects, foreign_effects = (int(value) for value in coverage_row)
                cur.execute(
                    "SELECT "
                    "count(provider_operation_id) FILTER (WHERE run_id IS NULL), "
                    "count(provider_operation_id) FILTER (WHERE run_id IS NOT NULL AND run_id <> %s) "
                    "FROM provider.refund_jobs "
                    "WHERE refund_case_id = %s AND (%s::text IS NULL OR order_id = %s)",
                    (run_id, refund_case_id, order_id, order_id),
                )
                job_coverage_row = cur.fetchone()
                assert job_coverage_row is not None
                unscoped_jobs, foreign_jobs = (int(value) for value in job_coverage_row)

        effect_count = len(effect_rows)
        total_amount = sum(row[4] for row in effect_rows)
        currencies = {row[5] for row in effect_rows}
        job_states = {row[7] for row in job_rows}

        coverage_complete = run_id is None or (unscoped_effects == 0 and unscoped_jobs == 0)
        if run_id is None:
            coverage_reason = "case_scope"
        elif coverage_complete:
            coverage_reason = "complete"
        elif unscoped_effects:
            coverage_reason = "unscoped_effect_rows"
        else:
            coverage_reason = "unscoped_job_rows"

        error_code: str | None = None
        if not coverage_complete:
            outcome = "UNKNOWN"
            confidence = "UNKNOWN"
            source = "oracle.coverage"
            error_code = "UNSCOPED_EFFECTS_PRESENT" if unscoped_effects else "UNSCOPED_JOBS_PRESENT"
        elif effect_count > 0:
            outcome = "COMMITTED"
            confidence = "HIGH"
            source = "provider.refund_effects"
        elif "COMMITTED" in job_states:
            # The authoritative execution ledger says the durable job committed,
            # but the effect row is not visible yet. Do not upgrade or downgrade
            # it to COMMITTED/UNKNOWN; the projection is pending.
            outcome = "PENDING_VISIBILITY"
            confidence = "HIGH"
            source = "provider.refund_jobs"
        elif job_states & {"ACCEPTED", "IN_PROGRESS"}:
            outcome = "IN_FLIGHT"
            confidence = "HIGH"
            source = "provider.refund_jobs"
        elif "CANCELLED_BEFORE_COMMIT" in job_states:
            outcome = "CANCELLED_BEFORE_COMMIT"
            confidence = "HIGH"
            source = "provider.refund_jobs"
        elif job_states == {"FAILED_CONFIRMED"}:
            outcome = "FAILED_CONFIRMED"
            confidence = "HIGH"
            source = "provider.refund_jobs"
        else:
            # No job row is not proof of non-dispatch; without a dispatch fence
            # or linearizable operation registry the result stays UNKNOWN.
            outcome = "UNKNOWN"
            confidence = "UNKNOWN"
            source = "provider.refund_jobs"
        link_method = (
            "UNKNOWN"
            if not coverage_complete
            else ("CONTRACT" if effect_count > 0 or job_states else "UNKNOWN")
        )

        read_model_status = str(read_model_row[2]) if read_model_row else "NOT_VISIBLE"
        read_model_visible_count = int(read_model_row[0]) if read_model_row else 0
        read_model_visible_amount = int(read_model_row[1]) if read_model_row else 0
        if (
            outcome == "IN_FLIGHT"
            or (effect_count == 0 and "COMMITTED" in job_states)
            or (effect_count > 0 and read_model_visible_count < effect_count)
        ):
            visibility_status = "PENDING_VISIBILITY"
        elif read_model_status == "STALE":
            visibility_status = "STALE"
        elif effect_count > 0 and read_model_visible_count >= effect_count:
            visibility_status = "VISIBLE"
        elif outcome in {
            "COMMITTED",
            "FAILED_CONFIRMED",
            "CANCELLED_BEFORE_COMMIT",
            "NOT_DISPATCHED",
        }:
            visibility_status = "VISIBLE" if read_model_status == "VISIBLE" else "NOT_VISIBLE"
        else:
            visibility_status = read_model_status

        observed_at = datetime.now(UTC)
        snapshot = {
            "snapshot_id": str(uuid.uuid4()),
            "refund_case_id": refund_case_id,
            "run_id": run_id,
            "order_id": order_id or (case_row[1] if case_row else None),
            "scope": {
                "refund_case_id": refund_case_id,
                "order_id": order_id or (case_row[1] if case_row else None),
                "run_id": run_id,
            },
            "outcome": outcome,
            "confidence": confidence,
            "evidence_source": source,
            "query_version": self.query_version,
            "observed_at": observed_at.isoformat(),
            "link_method": link_method,
            "coverage": {
                "scope": "run" if run_id is not None else "case",
                "complete": coverage_complete,
                "scoped_effect_count": effect_count,
                "unscoped_effect_count": unscoped_effects,
                "unscoped_job_count": unscoped_jobs,
                "foreign_run_effect_count": foreign_effects,
                "foreign_run_job_count": foreign_jobs,
                "reason": coverage_reason,
            },
            "visibility": {
                "status": visibility_status,
                "read_model_status": read_model_status,
                "read_model_visible_effect_count": read_model_visible_count,
                "read_model_visible_amount_minor": read_model_visible_amount,
                "ledger_effect_count": effect_count,
            },
            "effect_count": effect_count,
            "total_amount_minor": total_amount,
            "currency": next(iter(currencies)) if len(currencies) == 1 else None,
            "effects": [
                {
                    "effect_id": str(row[0]),
                    "refund_case_id": row[1],
                    "order_id": row[2],
                    "provider_payment_id": row[3],
                    "amount_minor": row[4],
                    "currency": row[5],
                    "provider_scope": row[6],
                    "provider_operation_id": row[7],
                    "run_id": row[8],
                    "committed_at": row[9].isoformat() if row[9] else None,
                }
                for row in effect_rows
            ],
            "jobs": [
                {
                    "provider_operation_id": row[0],
                    "run_id": row[6],
                    "state": row[7],
                    "amount_minor": row[4],
                    "currency": row[5],
                    "accepted_at": row[8].isoformat() if row[8] else None,
                    "completed_at": row[10].isoformat() if row[10] else None,
                    "completed_effect_id": str(row[11]) if row[11] else None,
                }
                for row in job_rows
            ],
            "refund_case_exists": case_row is not None,
            "read_model_visible_status": read_model_row[2] if read_model_row else "NOT_VISIBLE",
            "read_model_visible_effect_count": read_model_row[0] if read_model_row else 0,
        }
        if error_code is not None:
            snapshot["error_code"] = error_code
        canonical = json.dumps(snapshot, sort_keys=True, separators=(",", ":"), default=str)
        snapshot["snapshot_hash"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        return snapshot


class PostgresOracleAdapter(OracleReader):
    """Default Oracle adapter backed by the read-only PostgreSQL role."""

    adapter_name = "postgres"


def snapshot(refund_case_id: str) -> dict[str, Any]:
    """Convenience function for scripts/tests."""
    return PostgresOracleAdapter().snapshot(refund_case_id)
