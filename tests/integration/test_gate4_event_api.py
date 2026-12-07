"""Gate 4: append-only event API, monotonic sequence, owner-role immutability."""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import psycopg
import pytest

from services.api.app import build_app
from services.api.repository import Repository
from services.worker.store import RunStore

pytestmark = pytest.mark.integration

HOST = os.environ.get("ASL_PG_HOST", "127.0.0.1")
PORT = os.environ.get("ASL_PG_PORT", "55432")
BOOTSTRAP_PASSWORD = os.environ.get("POSTGRES_PASSWORD", "local-only-change-me")
CONTROL_URL = os.environ.get(
    "DATABASE_URL",
    f"postgresql+psycopg://asl_control_login:local-control-only-change-me@{HOST}:{PORT}/actionsemantics",
).replace("postgresql+psycopg://", "postgresql://")
BOOTSTRAP_URL = os.environ.get(
    "MIGRATION_DATABASE_URL",
    f"postgresql+psycopg://asl_bootstrap:{BOOTSTRAP_PASSWORD}@{HOST}:{PORT}/actionsemantics",
).replace("postgresql+psycopg://", "postgresql://")


def _new_run(store: RunStore) -> str:
    ids = store.create_fixture_run()
    run_id = ids["run_id"]
    store.start_run(run_id)
    return run_id


def _append(store: RunStore, run_id: str, index: int) -> dict[str, Any]:
    return store.append_event(
        run_id,
        event_type="agent.action.created",
        source_component="test_driver",
        attempt_origin="TEST_DRIVER",
        link_method="EXPLICIT",
        confidence="HIGH",
        attributes={"index": index},
    )


def test_sequence_is_monotonic_under_concurrent_appends() -> None:
    store = RunStore(CONTROL_URL)
    run_id = _new_run(store)

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda index: _append(store, run_id, index), range(8)))

    sequence_numbers = sorted(result["sequence_no"] for result in results)
    assert sequence_numbers == list(range(1, 9))

    with psycopg.connect(CONTROL_URL, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT sequence_no, attributes->>'index' FROM control.run_events "
            "WHERE run_id = %s ORDER BY sequence_no",
            (run_id,),
        )
        rows = cur.fetchall()
        assert [row[0] for row in rows] == list(range(1, 9))
        assert len({row[1] for row in rows}) == 8
        cur.execute(
            "SELECT last_sequence FROM control.runs WHERE id = %s",
            (run_id,),
        )
        assert cur.fetchone() == (8,)


def test_owner_role_cannot_update_or_delete_events() -> None:
    store = RunStore(CONTROL_URL)
    run_id = _new_run(store)
    appended = _append(store, run_id, 0)

    with psycopg.connect(BOOTSTRAP_URL, autocommit=True) as conn, conn.cursor() as cur:
        with pytest.raises(psycopg.Error, match="append-only"):
            cur.execute(
                "UPDATE control.run_events SET event_type = 'tampered' WHERE run_id = %s",
                (run_id,),
            )
        with pytest.raises(psycopg.Error, match="append-only"):
            cur.execute(
                "DELETE FROM control.run_events WHERE run_id = %s",
                (run_id,),
            )

        cur.execute(
            "SELECT event_id::text, event_type, sequence_no FROM control.run_events "
            "WHERE run_id = %s",
            (run_id,),
        )
        assert cur.fetchall() == [
            (appended["event_id"], "agent.action.created", appended["sequence_no"])
        ]


def test_owner_role_cannot_truncate_events() -> None:
    store = RunStore(CONTROL_URL)
    run_id = _new_run(store)
    appended = _append(store, run_id, 0)

    with psycopg.connect(BOOTSTRAP_URL, autocommit=True) as conn, conn.cursor() as cur:
        with pytest.raises(psycopg.Error, match="TRUNCATE is not permitted"):
            cur.execute("TRUNCATE control.run_events")

        cur.execute(
            "SELECT event_id::text, event_type, sequence_no FROM control.run_events "
            "WHERE run_id = %s",
            (run_id,),
        )
        assert cur.fetchall() == [
            (appended["event_id"], "agent.action.created", appended["sequence_no"])
        ]


def test_insert_must_match_the_run_watermark() -> None:
    store = RunStore(CONTROL_URL)
    run_id = _new_run(store)
    _append(store, run_id, 0)

    with psycopg.connect(BOOTSTRAP_URL, autocommit=True) as conn, conn.cursor() as cur:
        with pytest.raises(psycopg.Error, match="must equal the run watermark"):
            cur.execute(
                "INSERT INTO control.run_events "
                "(run_id, sequence_no, event_type, occurred_at, source_component, "
                " attempt_origin, link_method, confidence, redacted, attributes) "
                "VALUES (%s, 99, 'agent.action.created', now(), 'test_driver', "
                "'TEST_DRIVER', 'EXPLICIT', 'HIGH', TRUE, '{}'::jsonb)",
                (run_id,),
            )

        # A direct writer that advances the watermark in the same transaction
        # remains compatible with the append-only path.
        cur.execute(
            "UPDATE control.runs SET last_sequence = last_sequence + 1 WHERE id = %s",
            (run_id,),
        )
        cur.execute(
            "INSERT INTO control.run_events "
            "(run_id, sequence_no, event_type, occurred_at, source_component, "
            " attempt_origin, link_method, confidence, redacted, attributes) "
            "VALUES (%s, 2, 'agent.action.created', now(), 'test_driver', "
            "'TEST_DRIVER', 'EXPLICIT', 'HIGH', TRUE, '{}'::jsonb)",
            (run_id,),
        )
        cur.execute(
            "SELECT sequence_no FROM control.run_events WHERE run_id = %s ORDER BY sequence_no",
            (run_id,),
        )
        assert cur.fetchall() == [(1,), (2,)]


def test_report_read_is_not_capped_at_the_http_page_limit() -> None:
    """The HTTP events endpoint defaults to 1000; report reads must cross it."""
    store = RunStore(CONTROL_URL)
    run_id = _new_run(store)

    with psycopg.connect(BOOTSTRAP_URL, autocommit=True) as conn, conn.cursor() as cur:
        for sequence_no in range(1, 1002):
            cur.execute(
                "UPDATE control.runs SET last_sequence = %s WHERE id = %s",
                (sequence_no, run_id),
            )
            cur.execute(
                "INSERT INTO control.run_events "
                "(run_id, sequence_no, event_type, occurred_at, source_component, "
                " attempt_origin, link_method, confidence, redacted, attributes) "
                "VALUES (%s, %s, 'agent.action.created', now(), 'test_driver', "
                "'TEST_DRIVER', 'EXPLICIT', 'HIGH', TRUE, '{}'::jsonb)",
                (run_id, sequence_no),
            )

    repo = Repository(CONTROL_URL)
    # The paged API surface still caps a single request at 1000 by default.
    assert len(repo.list_events(run_id)) == 1000
    events = repo.list_all_events(run_id)

    assert len(events) == 1001
    assert [event["sequence_no"] for event in events] == list(range(1, 1002))


def test_event_routes_expose_no_mutation_methods(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", CONTROL_URL)
    app = build_app(token="test-control-token", repository=Repository(CONTROL_URL))
    event_routes = [
        route
        for route in app.routes
        if "events" in getattr(route, "path", "") or "run-events" in getattr(route, "path", "")
    ]
    assert event_routes
    for route in event_routes:
        methods: set[str] = set(getattr(route, "methods", set()) or set())
        assert methods <= {"GET", "POST"}, (getattr(route, "path", ""), methods)
