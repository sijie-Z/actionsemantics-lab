"""Worker crash/restart recovery: orphaned runs must end ERROR/UNKNOWN, never PASS/FAIL."""

from __future__ import annotations

import os
from typing import Any

import psycopg
import pytest

from services.worker.store import RunStore

pytestmark = pytest.mark.integration

CONTROL_URL = (
    "postgresql://asl_control_login:local-control-only-change-me@"
    f"{os.environ.get('ASL_PG_HOST', '127.0.0.1')}:{os.environ.get('ASL_PG_PORT', '55432')}"
    "/actionsemantics"
)


def _control() -> psycopg.Connection[Any]:
    return psycopg.connect(CONTROL_URL, autocommit=True)


def _make_stale_running_run(store: RunStore) -> str:
    run_id = store.create_fixture_run()["run_id"]
    with _control() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE control.runs "
            "SET state = 'RUNNING', started_at = now() - interval '1 hour' "
            "WHERE id = %s",
            (run_id,),
        )
    return run_id


def _run_state(run_id: str) -> tuple[str, str | None, Any, str | None]:
    with _control() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT state, result, finished_at, error_code FROM control.runs WHERE id = %s",
            (run_id,),
        )
        row = cur.fetchone()
        assert row is not None
        return row


def test_recover_orphaned_running_run(gate1_services: dict[str, Any]) -> None:
    store = RunStore(CONTROL_URL)
    run_id = _make_stale_running_run(store)

    recovered = store.recover_orphaned_runs(stale_after_seconds=60)

    # Other tests may leave older orphaned runs in the shared integration
    # database; this test owns only its freshly-created stale run.
    assert run_id in {item["run_id"] for item in recovered}
    assert {item["run_id"]: item["previous_state"] for item in recovered}[run_id] == "RUNNING"
    state, result, finished_at, error_code = _run_state(run_id)
    assert state == "ERROR"
    assert result == "UNKNOWN"
    assert error_code == "WORKER_LOST"
    assert finished_at is not None

    with _control() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT event_type, source_component, confidence, attributes "
            "FROM control.run_events WHERE run_id = %s ORDER BY sequence_no",
            (run_id,),
        )
        events = cur.fetchall()
        assert len(events) == 1
        event_type, source_component, confidence, attributes = events[0]
        assert event_type == "run.recovered"
        assert source_component == "orchestrator"
        assert confidence == "UNKNOWN"
        assert attributes["reason"] == "worker_restart"
        assert attributes["previous_state"] == "RUNNING"
        assert attributes["stale_after_seconds"] == 60

    # Idempotent: the run is terminal now, so a second sweep does not recover it
    # again. The sweep is not scoped to this run and may still pick up stale
    # runs other tests left in the shared integration database.
    second_sweep_ids = {
        item["run_id"] for item in store.recover_orphaned_runs(stale_after_seconds=60)
    }
    assert run_id not in second_sweep_ids
    with _control() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT count(*) FROM control.run_events WHERE run_id = %s",
            (run_id,),
        )
        assert cur.fetchone() == (1,)


def test_fresh_running_run_is_not_recovered(gate1_services: dict[str, Any]) -> None:
    store = RunStore(CONTROL_URL)
    run_id = store.create_fixture_run()["run_id"]
    store.start_run(run_id)

    recovered = store.recover_orphaned_runs(stale_after_seconds=300)

    assert all(item["run_id"] != run_id for item in recovered)
    state, result, finished_at, error_code = _run_state(run_id)
    assert state == "RUNNING"
    assert result is None
    assert error_code is None
    assert finished_at is None


def test_recovery_never_assigns_pass_or_fail(gate1_services: dict[str, Any]) -> None:
    store = RunStore(CONTROL_URL)
    running_id = _make_stale_running_run(store)
    queued_id = store.create_fixture_run()["run_id"]
    with _control() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE control.runs SET created_at = now() - interval '1 hour' WHERE id = %s",
            (queued_id,),
        )

    recovered = store.recover_orphaned_runs(stale_after_seconds=60)
    recovered_ids = {item["run_id"] for item in recovered}
    assert {running_id, queued_id} <= recovered_ids
    assert {item["run_id"]: item["previous_state"] for item in recovered}[queued_id] == "QUEUED"

    for run_id in (running_id, queued_id):
        state, result, finished_at, error_code = _run_state(run_id)
        assert state == "ERROR"
        assert result == "UNKNOWN"
        assert result not in {"PASS", "FAIL"}
        assert error_code == "WORKER_LOST"
        assert finished_at is not None


def test_api_startup_recovers_orphaned_runs(
    api_factory: Any,
    gate1_services: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ASL_RECOVER_ORPHANED_RUNS", "true")
    monkeypatch.setenv("ASL_RUN_STALE_SECONDS", "60")
    store = RunStore(CONTROL_URL)
    run_id = _make_stale_running_run(store)

    api_factory()

    state, result, _finished_at, error_code = _run_state(run_id)
    assert state == "ERROR"
    assert result == "UNKNOWN"
    assert error_code == "WORKER_LOST"
    with _control() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT event_type FROM control.run_events WHERE run_id = %s ORDER BY sequence_no",
            (run_id,),
        )
        assert [row[0] for row in cur.fetchall()] == ["run.recovered"]
