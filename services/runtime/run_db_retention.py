"""Retention/cleanup for isolated run databases.

This is deliberately an explicit maintenance operation, never an implicit
side effect of a run. It only considers control-plane runs in a terminal state
whose ``finished_at`` is older than the cutoff, and only drops databases whose
names exactly match the deterministic run-database form.

Dropping a run database does not delete control evidence (events, snapshots,
reports); those remain in the control database.
"""

from __future__ import annotations

import os
import re
from datetime import UTC, datetime
from typing import Any

import psycopg
from psycopg import sql

from services.runtime.run_db import database_name_for_run, url_for_database

TERMINAL_RUN_STATES = frozenset({"COMPLETED", "FAILED", "ERROR", "CANCELLED", "UNKNOWN"})


def _connect_url(value: str) -> str:
    return value.replace("postgresql+psycopg://", "postgresql://")


def _admin_database_url(admin_url: str) -> str:
    return url_for_database(_connect_url(admin_url), "postgres")


def configured_admin_targets() -> list[tuple[str, str]]:
    """Return (instance label, admin URL) pairs for configured instances."""
    targets: list[tuple[str, str]] = []
    primary = os.environ.get("RUN_DATABASE_ADMIN_URL", "").strip()
    if primary:
        targets.append(("primary", primary))
    provider = os.environ.get("PROVIDER_RUN_DATABASE_ADMIN_URL", "").strip()
    if provider:
        targets.append(("provider", provider))
    return targets


def select_candidates(
    control_url: str,
    *,
    older_than_days: int,
    admin_targets: list[tuple[str, str]] | None = None,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Return eligible databases without dropping anything."""
    if older_than_days < 0:
        raise ValueError("older_than_days must be non-negative")
    reference = now or datetime.now(UTC)
    cutoff = reference.timestamp() - older_than_days * 86400
    with psycopg.connect(_connect_url(control_url)) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT id::text, state, finished_at FROM control.runs "
            "WHERE finished_at IS NOT NULL "
            "AND state = ANY(%s) "
            "AND finished_at < to_timestamp(%s) "
            "ORDER BY finished_at",
            (list(TERMINAL_RUN_STATES), cutoff),
        )
        runs = cur.fetchall()
    by_database: dict[str, dict[str, Any]] = {}
    for run_id, state, finished_at in runs:
        database = database_name_for_run(run_id)
        if database is not None:
            by_database[database] = {
                "run_id": run_id,
                "state": state,
                "finished_at": finished_at.isoformat() if finished_at else None,
                "database": database,
            }
    candidates: list[dict[str, Any]] = []
    for instance, admin_url in (
        admin_targets if admin_targets is not None else configured_admin_targets()
    ):
        with psycopg.connect(_admin_database_url(admin_url)) as conn, conn.cursor() as cur:
            cur.execute("SELECT datname FROM pg_database WHERE datname LIKE 'asl_run_%'")
            databases = {row[0] for row in cur.fetchall()}
        for database, metadata in by_database.items():
            if database in databases:
                candidates.append({"instance": instance, **metadata})
    return candidates


def drop_candidate(admin_url: str, database: str) -> None:
    """Drop one exact run database; reject template/arbitrary names."""
    if not re.fullmatch(r"asl_run_[0-9a-f]{32}", database):
        raise ValueError(f"refusing to drop non-run database: {database}")
    with (
        psycopg.connect(_admin_database_url(admin_url), autocommit=True) as conn,
        conn.cursor() as cur,
    ):
        cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (database,))
        if cur.fetchone() is None:
            return
        cur.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(database)))


def run_retention(
    control_url: str,
    *,
    older_than_days: int,
    dry_run: bool = True,
    admin_targets: list[tuple[str, str]] | None = None,
) -> dict[str, Any]:
    targets = admin_targets if admin_targets is not None else configured_admin_targets()
    candidates = select_candidates(
        control_url,
        older_than_days=older_than_days,
        admin_targets=targets,
    )
    dropped: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    if not dry_run:
        target_urls = {instance: url for instance, url in targets}
        for candidate in candidates:
            admin_url = target_urls.get(candidate["instance"])
            if admin_url is None:
                errors.append(
                    {"database": candidate["database"], "error": "admin target disappeared"}
                )
                continue
            try:
                drop_candidate(admin_url, candidate["database"])
                dropped.append(candidate)
            except Exception as exc:  # noqa: BLE001 - report per-database failure
                errors.append({"database": candidate["database"], "error": type(exc).__name__})
    return {
        "older_than_days": older_than_days,
        "dry_run": dry_run,
        "candidates": candidates,
        "dropped": dropped,
        "errors": errors,
    }
