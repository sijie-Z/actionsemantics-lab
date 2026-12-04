"""Cancellation must not be silently overwritten by the worker."""

from __future__ import annotations

import asyncio
import os

import pytest

from services.worker.runner import execute_scripted_refund
from services.worker.store import RunStore

pytestmark = pytest.mark.integration

CONTROL_URL = (
    "postgresql://asl_control_login:local-control-only-change-me@"
    f"{os.environ.get('ASL_PG_HOST', '127.0.0.1')}:{os.environ.get('ASL_PG_PORT', '55432')}"
    "/actionsemantics"
)


def test_cancel_requested_before_worker_start_is_terminal(
    gate1_services: dict[str, object],
) -> None:
    store = RunStore(CONTROL_URL)
    run = store.create_fixture_run(name="cancel-before-worker")
    run_id = run["run_id"]
    assert store.request_cancel(run_id) == "CANCEL_REQUESTED"
    store.start_run(run_id)  # must not overwrite CANCEL_REQUESTED

    result = asyncio.run(
        execute_scripted_refund(
            store,
            run_id=run_id,
            mcp_url="http://127.0.0.1:1/mcp",
            initial_state={
                "refund_case_id": "CASE-G1-001",
                "order_id": "ORDER-G1-001",
                "provider_payment_id": "PAY-G1-001",
                "amount_minor": 5000,
                "currency": "USD",
            },
            expected_effect_count=1,
        )
    )

    assert result["result"] == "CANCELLED"
    stored = store.get_run_state(run_id)
    assert stored == ("CANCELLED", "CANCELLED")

    import psycopg

    with psycopg.connect(CONTROL_URL) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT event_type, attributes FROM control.run_events "
            "WHERE run_id = %s ORDER BY sequence_no",
            (run_id,),
        )
        events = cur.fetchall()
    event_types = [event[0] for event in events]
    assert "custom.run.cancel.observed" in event_types
    assert event_types[-1] == "run.finalized"
    assert events[-1][1]["run_result"] == "CANCELLED"
