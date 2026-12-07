"""Append-only run verdicts and the PASS evidence invariant."""

from __future__ import annotations

import os
import uuid
from pathlib import Path
from typing import Any

import httpx2
import psycopg
import pytest
from psycopg.types.json import Jsonb

from packages.contracts.loader import load_raw
from services.api.reconciliation import reconcile_run_result
from services.api.repository import Repository
from services.worker.store import RunStore

pytestmark = pytest.mark.integration

TOKEN = "test-control-token"
ROOT = Path(__file__).resolve().parents[2]
GATE1_CONTRACT = ROOT / "tests/fixtures/refund_gate1.contract.yaml"
CONTROL_URL = (
    "postgresql://asl_control_login:local-control-only-change-me@"
    f"{os.environ.get('ASL_PG_HOST', '127.0.0.1')}:{os.environ.get('ASL_PG_PORT', '55432')}"
    "/actionsemantics"
)
BOOTSTRAP_URL = os.environ.get(
    "MIGRATION_DATABASE_URL",
    "postgresql+psycopg://asl_bootstrap:"
    f"{os.environ.get('POSTGRES_PASSWORD', 'local-only-change-me')}@"
    f"{os.environ.get('ASL_PG_HOST', '127.0.0.1')}:{os.environ.get('ASL_PG_PORT', '55432')}"
    "/actionsemantics",
).replace("postgresql+psycopg://", "postgresql://")


def _snapshot(outcome: str = "COMMITTED") -> dict[str, object]:
    return {
        "outcome": outcome,
        "confidence": "HIGH",
        "link_method": "CONTRACT",
        "effect_count": 1,
        "total_amount_minor": 5000,
        "evidence_source": "test.verdict_fixture",
        "query_version": "test-v1",
        "observed_at": "2026-12-05T00:00:00+00:00",
    }


def _verdicts(run_id: str) -> list[tuple[Any, ...]]:
    with psycopg.connect(CONTROL_URL) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT version, status, reason, oracle_snapshot_id, event_watermark, "
            "contract_hash, supersedes_verdict_id::text "
            "FROM control.run_verdicts WHERE run_id = %s ORDER BY version",
            (run_id,),
        )
        return list(cur.fetchall())


def _event_types(run_id: str) -> list[str]:
    with psycopg.connect(CONTROL_URL) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT event_type FROM control.run_events WHERE run_id = %s ORDER BY sequence_no",
            (run_id,),
        )
        return [str(row[0]) for row in cur.fetchall()]


def test_pass_without_final_snapshot_is_downgraded() -> None:
    store = RunStore(CONTROL_URL)
    run_id = store.create_fixture_run()["run_id"]

    effective = store.finalize_run(run_id, state="COMPLETED", result="PASS")
    assert effective == "UNKNOWN"
    assert store.get_run_state(run_id) == ("COMPLETED", "UNKNOWN")

    rows = _verdicts(run_id)
    assert len(rows) == 1
    version, status, reason, snapshot_id, watermark, contract_hash, supersedes = rows[0]
    assert (version, status, reason) == (1, "UNKNOWN", "finalize")
    assert snapshot_id is None
    assert int(watermark) >= 1
    assert contract_hash is not None
    assert supersedes is None
    assert "custom.run.verdict_downgraded" in _event_types(run_id)


def test_pass_with_authoritative_final_snapshot_is_recorded() -> None:
    store = RunStore(CONTROL_URL)
    run_id = store.create_fixture_run()["run_id"]
    snapshot_id = store.record_snapshot(
        run_id,
        logical_action_id="la-verdict-test",
        checkpoint="final",
        snapshot=_snapshot(),
    )

    effective = store.finalize_run(run_id, state="COMPLETED", result="PASS")
    assert effective == "PASS"
    assert store.get_run_state(run_id) == ("COMPLETED", "PASS")

    rows = _verdicts(run_id)
    assert len(rows) == 1
    version, status, reason, verdict_snapshot, watermark, contract_hash, supersedes = rows[0]
    assert (version, status, reason) == (1, "PASS", "finalize")
    assert str(verdict_snapshot) == snapshot_id
    assert int(watermark) >= 0
    assert contract_hash is not None
    assert supersedes is None
    assert "custom.run.verdict_downgraded" not in _event_types(run_id)


def test_reconciliation_appends_a_new_version() -> None:
    store = RunStore(CONTROL_URL)
    run_id = store.create_fixture_run()["run_id"]
    store.record_snapshot(
        run_id,
        logical_action_id="la-verdict-test",
        checkpoint="final",
        snapshot=_snapshot(),
    )
    assert store.finalize_run(run_id, state="COMPLETED", result="PASS") == "PASS"

    effective = store.finalize_run(
        run_id,
        state="COMPLETED",
        result="FAIL",
        reason="contract_reconciliation",
    )
    assert effective == "FAIL"
    assert store.get_run_state(run_id) == ("COMPLETED", "FAIL")

    rows = _verdicts(run_id)
    assert [row[0] for row in rows] == [1, 2]
    assert rows[0][1] == "PASS"
    assert rows[1][1] == "FAIL"
    assert rows[1][2] == "contract_reconciliation"
    with psycopg.connect(CONTROL_URL) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT id::text FROM control.run_verdicts WHERE run_id = %s AND version = 1",
            (run_id,),
        )
        first_row = cur.fetchone()
    assert first_row is not None
    assert rows[1][6] == first_row[0]


def test_report_weakest_link_downgrade_is_persisted() -> None:
    """A weak effect edge turns a contract PASS into a persisted UNKNOWN.

    The report evaluator still passes the contract; only the weakest-link
    aggregation downgrades the verdict. Reconciliation must persist UNKNOWN as
    a new verdict version, leaving the original PASS and its events intact.
    """
    store = RunStore(CONTROL_URL)
    run_id = store.create_fixture_run()["run_id"]
    with psycopg.connect(BOOTSTRAP_URL, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE control.effect_contracts c SET contract_json = %s "
            "FROM control.scenarios s JOIN control.runs r ON r.scenario_id = s.id "
            "WHERE r.id = %s AND s.contract_id = c.id",
            (Jsonb(load_raw(GATE1_CONTRACT)), run_id),
        )
    action_id = store.create_logical_action(
        run_id, business_identity={"refund_case_id": "CASE-G1-001"}
    )
    store.record_snapshot(
        run_id,
        logical_action_id=action_id,
        checkpoint="final",
        snapshot={
            "outcome": "COMMITTED",
            "confidence": "HIGH",
            "link_method": "CONTRACT",
            "effect_count": 1,
            "total_amount_minor": 5000,
            "currency": "USD",
            "effects": [{"provider_payment_id": "PAY-G1-001"}],
            "evidence_source": "provider.refund_effects",
        },
    )
    store.append_event(
        run_id,
        event_type="provider.effect.committed",
        source_component="payment_simulator",
        attempt_origin="AGENT",
        link_method="HEURISTIC",
        confidence="LOW",
        logical_action_id=action_id,
        effect_id=str(uuid.uuid4()),
        attributes={"amount_minor": 5000, "currency": "USD"},
    )
    assert store.finalize_run(run_id, state="COMPLETED", result="PASS") == "PASS"

    effective = reconcile_run_result(Repository(CONTROL_URL), store, run_id)

    assert effective == "UNKNOWN"
    assert store.get_run_state(run_id) == ("COMPLETED", "UNKNOWN")
    rows = _verdicts(run_id)
    assert [row[0] for row in rows] == [1, 2]
    assert [row[1] for row in rows] == ["PASS", "UNKNOWN"]
    assert rows[1][2] == "contract_reconciliation"
    assert "custom.run.result_reconciled" in _event_types(run_id)
    with psycopg.connect(CONTROL_URL) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT attributes FROM control.run_events "
            "WHERE run_id = %s AND event_type = 'custom.run.result_reconciled'",
            (run_id,),
        )
        attributes = cur.fetchone()
    assert attributes is not None
    assert attributes[0]["previous_result"] == "PASS"
    assert attributes[0]["report_result"] == "UNKNOWN"
    assert attributes[0]["contract_result"] == "PASS"
    assert attributes[0]["causal_link_method"] == "HEURISTIC"
    assert attributes[0]["causal_confidence"] == "LOW"
    assert attributes[0]["violation_codes"] == ["EVIDENCE_INSUFFICIENT"]


def test_trigger_downgrades_direct_pass_without_snapshot() -> None:
    store = RunStore(CONTROL_URL)
    run_id = store.create_fixture_run()["run_id"]

    with psycopg.connect(CONTROL_URL) as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "UPDATE control.runs SET state = 'COMPLETED', result = 'PASS' WHERE id = %s",
            (run_id,),
        )
        cur.execute("SELECT result FROM control.runs WHERE id = %s", (run_id,))
        row = cur.fetchone()
    assert row is not None
    assert row[0] == "UNKNOWN"


def test_api_exposes_latest_verdict_version(
    api_factory: Any, gate1_services: dict[str, Any]
) -> None:
    store = RunStore(CONTROL_URL)
    run_id = store.create_fixture_run()["run_id"]
    store.record_snapshot(
        run_id,
        logical_action_id="la-verdict-api",
        checkpoint="final",
        snapshot=_snapshot(),
    )
    assert store.finalize_run(run_id, state="COMPLETED", result="PASS") == "PASS"

    api_url = api_factory()
    with httpx2.Client(base_url=api_url, timeout=10.0) as client:
        response = client.get(
            f"/api/v1/runs/{run_id}",
            headers={"Authorization": f"Bearer {TOKEN}"},
        )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["result"] == "PASS"
    assert payload["verdict_version"] == 1
    assert payload["verdict_id"] is not None
    assert str(uuid.UUID(payload["verdict_id"])) == payload["verdict_id"]
