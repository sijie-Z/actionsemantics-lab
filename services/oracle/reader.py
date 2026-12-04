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
from services.runtime.run_db import database_url_for_run, profile_enabled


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

    query_version = "oracle-refund-v1"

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
        if profile_enabled() and run_id is None:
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

        effect_count = len(effect_rows)
        total_amount = sum(row[4] for row in effect_rows)
        currencies = {row[5] for row in effect_rows}
        job_states = {row[7] for row in job_rows}

        if effect_count > 0:
            outcome = "COMMITTED"
            confidence = "HIGH"
            source = "provider.refund_effects"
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
        link_method = "CONTRACT" if effect_count > 0 or job_states else "UNKNOWN"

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
        canonical = json.dumps(snapshot, sort_keys=True, separators=(",", ":"), default=str)
        snapshot["snapshot_hash"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        return snapshot


class PostgresOracleAdapter(OracleReader):
    """Default Oracle adapter backed by the read-only PostgreSQL role."""

    adapter_name = "postgres"


def snapshot(refund_case_id: str) -> dict[str, Any]:
    """Convenience function for scripts/tests."""
    return PostgresOracleAdapter().snapshot(refund_case_id)
