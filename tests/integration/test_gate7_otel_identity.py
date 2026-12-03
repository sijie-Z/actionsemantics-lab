"""FR-054: OTel trace/span are observation metadata, never business identity.

The store, event API, and three-lane timeline must keep identity in
``logical_action_id`` / ``attempt_id``. These tests prove that:

* two events with the same ``trace_id``/``span_id`` but different logical
  actions and business entities are neither merged nor reported as one action;
* one logical action whose attempts crossed different traces is still one
  action, correlated by explicit fields rather than trace equality.

The timeline groups by ``source_component`` only; the event query returns rows
verbatim. No assertion below relies on trace/span for grouping.
"""

from __future__ import annotations

import os
from typing import Any

import httpx2
import psycopg
import pytest

from services.worker.store import RunStore

pytestmark = pytest.mark.integration

TOKEN = "test-control-token"
CONTROL_URL = (
    "postgresql://asl_control_login:local-control-only-change-me@"
    f"{os.environ.get('ASL_PG_HOST', '127.0.0.1')}:{os.environ.get('ASL_PG_PORT', '55432')}"
    "/actionsemantics"
)
SHARED_TRACE = "4bf92f3577b34da6a3ce929d0e0e4736"
SHARED_SPAN = "00f067aa0ba902b7"
TRACE_A = "0af7651916cd43dd8448eb211c80319c"
TRACE_B = "b7ad6b7169203331e5f4c0a7c5c7f2d1"
SPAN_A = "b7ad6b7169203331"
SPAN_B = "c4a1d2e3f4051627"


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {TOKEN}"}


async def _events_and_timeline(
    api_url: str,
    run_id: str,
) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    async with httpx2.AsyncClient(base_url=api_url, timeout=10.0) as client:
        events_response = await client.get(f"/api/v1/runs/{run_id}/events", headers=_headers())
        assert events_response.status_code == 200, events_response.text
        timeline_response = await client.get(f"/api/v1/runs/{run_id}/timeline", headers=_headers())
        assert timeline_response.status_code == 200, timeline_response.text
    events = events_response.json()
    lanes = {lane["lane"]: lane["events"] for lane in timeline_response.json()["lanes"]}
    return events, lanes


async def test_same_trace_span_does_not_merge_distinct_logical_actions(
    api_factory: Any,
) -> None:
    store = RunStore(CONTROL_URL)
    ids = store.create_fixture_run(name="fr-054-shared-trace")
    run_id = ids["run_id"]
    store.start_run(run_id)

    action_a = store.create_logical_action(
        run_id, business_identity={"refund_case_id": "CASE-OTEL-A"}
    )
    action_b = store.create_logical_action(
        run_id, business_identity={"refund_case_id": "CASE-OTEL-B"}
    )
    attempt_a = store.create_attempt(action_a, attempt_no=1)
    attempt_b = store.create_attempt(action_b, attempt_no=1)

    first = store.append_event(
        run_id,
        event_type="agent.action.created",
        source_component="agent",
        attempt_origin="AGENT",
        link_method="EXPLICIT",
        confidence="HIGH",
        logical_action_id=action_a,
        attempt_id=attempt_a,
        trace_id=SHARED_TRACE,
        span_id=SHARED_SPAN,
        protocol_revision="2026-07-28",
        attributes={"refund_case_id": "CASE-OTEL-A"},
    )
    second = store.append_event(
        run_id,
        event_type="agent.action.created",
        source_component="agent",
        attempt_origin="AGENT",
        link_method="EXPLICIT",
        confidence="HIGH",
        logical_action_id=action_b,
        attempt_id=attempt_b,
        trace_id=SHARED_TRACE,
        span_id=SHARED_SPAN,
        protocol_revision="2026-07-28",
        attributes={"refund_case_id": "CASE-OTEL-B"},
    )
    assert first["sequence_no"] != second["sequence_no"]
    store.finalize_run(run_id, state="COMPLETED", result="UNKNOWN")

    events, lanes = await _events_and_timeline(api_factory(), run_id)

    assert len(events) == 2
    assert {event["trace_id"] for event in events} == {SHARED_TRACE}
    assert {event["span_id"] for event in events} == {SHARED_SPAN}
    # Same observation trace, two distinct logical actions and attempts.
    assert {event["logical_action_id"] for event in events} == {action_a, action_b}
    assert len({event["attempt_id"] for event in events}) == 2
    assert {event["attributes"]["refund_case_id"] for event in events} == {
        "CASE-OTEL-A",
        "CASE-OTEL-B",
    }
    assert all(event["link_method"] == "EXPLICIT" for event in events)
    assert all(event["confidence"] == "HIGH" for event in events)

    # The agent lane carries both rows; trace equality did not collapse them.
    agent_events = lanes["agent"]
    assert len(agent_events) == 2
    assert len({event["trace_id"] for event in agent_events}) == 1
    assert len({event["logical_action_id"] for event in agent_events}) == 2
    assert {event["attributes"]["refund_case_id"] for event in agent_events} == {
        "CASE-OTEL-A",
        "CASE-OTEL-B",
    }

    with psycopg.connect(CONTROL_URL) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT count(*) FROM control.run_events WHERE run_id = %s AND trace_id = %s",
            (run_id, SHARED_TRACE),
        )
        assert cur.fetchone() == (2,)
        cur.execute(
            "SELECT count(DISTINCT logical_action_id) FROM control.run_events WHERE run_id = %s",
            (run_id,),
        )
        assert cur.fetchone() == (2,)
        cur.execute(
            "SELECT id, business_identity->>'refund_case_id' "
            "FROM control.logical_actions WHERE run_id = %s ORDER BY id",
            (run_id,),
        )
        actions = cur.fetchall()
    assert len(actions) == 2
    assert {row[1] for row in actions} == {"CASE-OTEL-A", "CASE-OTEL-B"}


async def test_same_logical_action_across_different_traces_stays_one_action(
    api_factory: Any,
) -> None:
    store = RunStore(CONTROL_URL)
    ids = store.create_fixture_run(name="fr-054-cross-trace")
    run_id = ids["run_id"]
    store.start_run(run_id)

    action_id = store.create_logical_action(
        run_id, business_identity={"refund_case_id": "CASE-OTEL-C"}
    )
    first_attempt = store.create_attempt(action_id, attempt_no=1, attempt_origin="AGENT")
    retry_attempt = store.create_attempt(
        action_id,
        attempt_no=2,
        attempt_origin="CLIENT_SDK",
        parent_attempt_id=first_attempt,
    )
    store.append_event(
        run_id,
        event_type="agent.action.created",
        source_component="agent",
        attempt_origin="AGENT",
        link_method="EXPLICIT",
        confidence="HIGH",
        logical_action_id=action_id,
        attempt_id=first_attempt,
        trace_id=TRACE_A,
        span_id=SPAN_A,
        protocol_revision="2026-07-28",
        attributes={"refund_case_id": "CASE-OTEL-C"},
    )
    store.append_event(
        run_id,
        event_type="agent.retry.decision",
        source_component="test_driver",
        attempt_origin="CLIENT_SDK",
        link_method="EXPLICIT",
        confidence="HIGH",
        logical_action_id=action_id,
        attempt_id=retry_attempt,
        trace_id=TRACE_B,
        span_id=SPAN_B,
        protocol_revision="2026-07-28",
        attributes={"parent_attempt_id": first_attempt, "attempt_no": 2},
    )
    store.finalize_run(run_id, state="COMPLETED", result="UNKNOWN")

    events, lanes = await _events_and_timeline(api_factory(), run_id)
    timeline_events = [event for lane_events in lanes.values() for event in lane_events]

    assert len(events) == 2
    # Different observation traces do not split one logical action.
    assert {event["trace_id"] for event in events} == {TRACE_A, TRACE_B}
    assert {event["logical_action_id"] for event in events} == {action_id}
    assert {event["attempt_id"] for event in events} == {first_attempt, retry_attempt}
    assert {event["attempt_origin"] for event in events} == {"AGENT", "CLIENT_SDK"}
    assert len(timeline_events) == 2
    assert {event["logical_action_id"] for event in timeline_events} == {action_id}

    with psycopg.connect(CONTROL_URL) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT id FROM control.logical_actions WHERE run_id = %s",
            (run_id,),
        )
        assert cur.fetchall() == [(action_id,)]
        cur.execute(
            "SELECT attempt_no, attempt_origin, parent_attempt_id::text "
            "FROM control.attempts WHERE logical_action_id = %s ORDER BY attempt_no",
            (action_id,),
        )
        attempts = cur.fetchall()
        cur.execute(
            "SELECT count(DISTINCT trace_id) FROM control.run_events WHERE run_id = %s",
            (run_id,),
        )
        trace_count = cur.fetchone()
    assert [row[0] for row in attempts] == [1, 2]
    assert [row[1] for row in attempts] == ["AGENT", "CLIENT_SDK"]
    assert attempts[0][2] is None
    assert attempts[1][2] == first_attempt
    assert trace_count == (2,)
