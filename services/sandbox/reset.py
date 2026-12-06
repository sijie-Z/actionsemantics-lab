"""Fresh-sandbox provisioning for Gate 5 Replay.

Replay never deletes append-only effects. Instead it provisions a new
synthetic order/refund case/payment authorization scope, so every replay has a
clean ledger while the original run's evidence stays immutable.
"""

from __future__ import annotations

import os
from typing import Any

import psycopg


def _sandbox_url() -> str:
    url = os.environ.get("SANDBOX_DATABASE_URL")
    if not url:
        raise RuntimeError("SANDBOX_DATABASE_URL is required for fresh-sandbox replay")
    return url.replace("postgresql+psycopg://", "postgresql://")


def sandbox_identifiers(initial_state: dict[str, Any], suffix: str) -> dict[str, Any]:
    """Return the deterministic identifiers for a replay sandbox without writing."""
    if not suffix or not suffix.isalnum():
        raise ValueError("sandbox suffix must be alphanumeric")
    amount = int(initial_state["amount_minor"])
    order_total = int(initial_state.get("order_total_minor", amount * 2))
    captured = int(initial_state.get("captured_amount_minor", order_total))
    return {
        "refund_case_id": f"CASE-REPLAY-{suffix}",
        "order_id": f"ORDER-REPLAY-{suffix}",
        "provider_payment_id": f"PAY-REPLAY-{suffix}",
        "amount_minor": amount,
        "currency": str(initial_state["currency"]),
        "order_total_minor": order_total,
        "captured_amount_minor": captured,
    }


def ensure_sandbox_scope(initial_state: dict[str, Any], url: str | None = None) -> None:
    """Ensure an arbitrary scenario initial_state exists in one database.

    Used for non-replay runs under per-run database isolation, where the cloned
    template only contains the bootstrap seed.
    """
    connection_url = (url or _sandbox_url()).replace("postgresql+psycopg://", "postgresql://")
    order_id = str(initial_state["order_id"])
    case_id = str(initial_state["refund_case_id"])
    payment_id = str(initial_state["provider_payment_id"])
    currency = str(initial_state["currency"])
    amount = int(initial_state["amount_minor"])
    order_total = int(initial_state.get("order_total_minor", amount * 2))
    captured = int(initial_state.get("captured_amount_minor", order_total))
    with psycopg.connect(connection_url) as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "INSERT INTO business.orders (order_id, currency, total_minor, status) "
            "VALUES (%s, %s, %s, 'CAPTURED') ON CONFLICT (order_id) DO NOTHING",
            (order_id, currency, order_total),
        )
        cur.execute(
            "INSERT INTO business.refund_cases "
            "(refund_case_id, order_id, requested_amount_minor, currency, state) "
            "VALUES (%s, %s, %s, %s, 'OPEN') "
            "ON CONFLICT (refund_case_id) DO NOTHING",
            (case_id, order_id, amount, currency),
        )
        cur.execute(
            "INSERT INTO provider.payment_authorizations "
            "(provider_payment_id, order_id, currency, captured_amount_minor) "
            "VALUES (%s, %s, %s, %s) ON CONFLICT (provider_payment_id) DO NOTHING",
            (payment_id, order_id, currency, captured),
        )


def provision_sandbox(
    initial_state: dict[str, Any], suffix: str, url: str | None = None
) -> dict[str, Any]:
    """Insert a fresh synthetic refund scope and return its identifiers."""
    fresh = sandbox_identifiers(initial_state, suffix)
    case_id = fresh["refund_case_id"]
    order_id = fresh["order_id"]
    payment_id = fresh["provider_payment_id"]
    currency = fresh["currency"]
    amount = fresh["amount_minor"]
    order_total = fresh["order_total_minor"]
    captured = fresh["captured_amount_minor"]
    connection_url = (url or _sandbox_url()).replace("postgresql+psycopg://", "postgresql://")
    with psycopg.connect(connection_url) as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "INSERT INTO business.orders (order_id, currency, total_minor, status) "
            "VALUES (%s, %s, %s, 'CAPTURED')",
            (order_id, currency, order_total),
        )
        cur.execute(
            "INSERT INTO business.refund_cases "
            "(refund_case_id, order_id, requested_amount_minor, currency, state) "
            "VALUES (%s, %s, %s, %s, 'OPEN')",
            (case_id, order_id, amount, currency),
        )
        cur.execute(
            "INSERT INTO provider.payment_authorizations "
            "(provider_payment_id, order_id, currency, captured_amount_minor) "
            "VALUES (%s, %s, %s, %s)",
            (payment_id, order_id, currency, captured),
        )
    return fresh
