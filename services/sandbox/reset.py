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


def provision_sandbox(
    initial_state: dict[str, Any], suffix: str, url: str | None = None
) -> dict[str, Any]:
    """Insert a fresh synthetic refund scope and return its identifiers."""
    if not suffix or not suffix.isalnum():
        raise ValueError("sandbox suffix must be alphanumeric")
    connection_url = (url or _sandbox_url()).replace("postgresql+psycopg://", "postgresql://")
    case_id = f"CASE-REPLAY-{suffix}"
    order_id = f"ORDER-REPLAY-{suffix}"
    payment_id = f"PAY-REPLAY-{suffix}"
    currency = str(initial_state["currency"])
    amount = int(initial_state["amount_minor"])
    order_total = int(initial_state.get("order_total_minor", amount * 2))
    captured = int(initial_state.get("captured_amount_minor", order_total))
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
    return {
        "refund_case_id": case_id,
        "order_id": order_id,
        "provider_payment_id": payment_id,
        "amount_minor": amount,
        "currency": currency,
        "order_total_minor": order_total,
        "captured_amount_minor": captured,
    }
