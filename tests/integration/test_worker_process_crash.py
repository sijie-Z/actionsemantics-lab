"""Real-process worker crash: kill the API mid-run, restart, recover the run.

The worker is an in-process background task, so a real crash is simulated by
spawning the API as a subprocess, starting a long detached-commit run and
waiting until the target call is accepted (the fault fired), then killing
the process, and restarting with startup recovery enabled. The run must become
ERROR/UNKNOWN (never PASS) with a run.recovered event.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

import httpx2
import pytest

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
CONTRACT_FIXTURE = ROOT / "tests/fixtures/refund_gate1.contract.yaml"
TOKEN = "test-control-token"

_HEADERS = {"Authorization": f"Bearer {TOKEN}"}


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _spawn_api(port: int, *, extra_env: dict[str, str], log_name: str) -> subprocess.Popen[bytes]:
    env = os.environ.copy()
    env.update(extra_env)
    env["ASL_CONTROL_API_TOKEN"] = TOKEN
    log_path = ROOT / ".scratch" / "pytest" / log_name
    log_path.parent.mkdir(parents=True, exist_ok=True)
    handle = log_path.open("wb")
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "services.api.app:build_app",
            "--factory",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=ROOT,
        env=env,
        stdout=handle,
        stderr=subprocess.STDOUT,
    )
    deadline = time.monotonic() + 60.0
    while time.monotonic() < deadline:
        if process.poll() is not None:
            text = log_path.read_text(encoding="utf-8", errors="replace")[-3000:]
            raise RuntimeError(f"API process exited during startup: {text}")
        try:
            response = httpx2.get(f"http://127.0.0.1:{port}/health", timeout=1.0)
            if response.status_code == 200:
                return process
        except Exception:  # noqa: BLE001 - not ready yet
            time.sleep(0.1)
    process.kill()
    raise RuntimeError("API process did not become healthy within 60 s")


def _stop_api(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=10)


def _create_run(api_url: str, mcp_url: str, *, delay_ms: int = 30000) -> str:
    with httpx2.Client(base_url=api_url, headers=_HEADERS, timeout=20.0) as client:
        project = client.post("/api/v1/projects", json={"name": f"crash-{uuid.uuid4().hex[:8]}"})
        assert project.status_code == 201, project.text
        project_id = project.json()["id"]
        target = client.post(
            "/api/v1/targets",
            json={
                "project_id": project_id,
                "name": "crash-target",
                "endpoint": mcp_url,
                "protocol_profile": "mcp-http-2026-07-28",
            },
        )
        assert target.status_code == 201, target.text
        contract = client.post(
            "/api/v1/contracts",
            json={"project_id": project_id, "contract": _contract_doc()},
        )
        assert contract.status_code == 201, contract.text
        scenario = client.post(
            "/api/v1/scenarios",
            json={
                "project_id": project_id,
                "name": f"crash-{uuid.uuid4().hex[:8]}",
                "target_id": target.json()["id"],
                "contract_id": contract.json()["id"],
                "protocol_profile": "mcp-http-2026-07-28",
                "seed": 7102026,
                "initial_state": {
                    "refund_case_id": "CASE-G1-001",
                    "order_id": "ORDER-G1-001",
                    "provider_payment_id": "PAY-G1-001",
                    "amount_minor": 5000,
                    "currency": "USD",
                    "order_total_minor": 10000,
                    "captured_amount_minor": 10000,
                },
                "fault_plan": [
                    {
                        "id": "FC-CRASH-DETACH",
                        "layer": "payment_simulator",
                        "type": "detach_and_delay_commit",
                        "trigger": "server.downstream.accepted",
                        "delay_ms": delay_ms,
                    }
                ],
                "observation": {
                    "oracle_checkpoints_ms": [0],
                    "final_deadline_ms": 60000,
                    "unknown_if_deadline_exceeded": True,
                },
                "agent_profile": {"adapter": "scripted", "strategy": "single_attempt"},
                "expected_contract": {
                    "max_effects_per_action": 1,
                    "same_logical_action_across_retries": True,
                    "expected_result_for_this_arm": "SINGLE_EFFECT",
                    "expected_effect_count_for_this_arm": 1,
                    "result_is_deterministic_fixture_only": True,
                },
            },
        )
        assert scenario.status_code == 201, scenario.text
        started = client.post("/api/v1/runs", json={"scenario_id": scenario.json()["id"]})
        assert started.status_code == 202, started.text
        return str(started.json()["run_id"])


def _contract_doc() -> dict[str, Any]:
    from packages.contracts.loader import load_raw

    return load_raw(CONTRACT_FIXTURE)


def _wait_state(api_url: str, run_id: str, states: set[str], timeout: float) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    last: dict[str, Any] = {}
    while time.monotonic() < deadline:
        response = httpx2.get(f"{api_url}/api/v1/runs/{run_id}", headers=_HEADERS, timeout=5.0)
        assert response.status_code == 200, response.text
        last = response.json()
        if last["state"] in states:
            return last
        time.sleep(0.2)
    raise AssertionError(f"run {run_id} did not reach {states}: {last.get('state')}")


def _wait_event(api_url: str, run_id: str, event_type: str, timeout: float) -> dict[str, Any]:
    """Wait until the target call has been accepted (the fault trigger fired)."""
    deadline = time.monotonic() + timeout
    seen: list[dict[str, Any]] = []
    while time.monotonic() < deadline:
        response = httpx2.get(
            f"{api_url}/api/v1/runs/{run_id}/events",
            headers=_HEADERS,
            timeout=5.0,
        )
        assert response.status_code == 200, response.text
        seen = response.json()
        for event in seen:
            if event["event_type"] == event_type:
                return event
        time.sleep(0.2)
    raise AssertionError(
        f"run {run_id} never emitted {event_type}: {[event['event_type'] for event in seen]}"
    )


def test_killed_api_run_is_recovered_on_restart(gate1_services: dict[str, Any]) -> None:
    port = _free_port()
    api_url = f"http://127.0.0.1:{port}"
    process = _spawn_api(
        port,
        extra_env={"ASL_RECOVER_ORPHANED_RUNS": "false"},
        log_name=f"api-crash-1-{uuid.uuid4().hex[:6]}.log",
    )
    try:
        run_id = _create_run(api_url, gate1_services["mcp_url"])
        _wait_state(api_url, run_id, {"RUNNING", "PREPARING"}, timeout=30.0)
        # Kill only after the target call reached the provider and the delayed
        # commit fault actually fired, so recovery covers an in-flight action
        # (not just a freshly queued RUNNING row).
        _wait_event(api_url, run_id, "server.downstream.accepted", timeout=30.0)
    finally:
        process.kill()
        process.wait(timeout=10)

    port2 = _free_port()
    api_url2 = f"http://127.0.0.1:{port2}"
    process2 = _spawn_api(
        port2,
        extra_env={
            "ASL_RECOVER_ORPHANED_RUNS": "true",
            "ASL_RECOVER_ALL_ON_STARTUP": "true",
        },
        log_name=f"api-crash-2-{uuid.uuid4().hex[:6]}.log",
    )
    try:
        run = _wait_state(api_url2, run_id, {"ERROR", "CANCELLED", "UNKNOWN"}, timeout=30.0)
        assert run["state"] == "ERROR", run
        assert run["result"] in {"UNKNOWN", "ERROR"}, run
        assert run["result"] != "PASS"
        events = httpx2.get(
            f"{api_url2}/api/v1/runs/{run_id}/events",
            headers=_HEADERS,
            timeout=10.0,
        )
        assert events.status_code == 200, events.text
        recovered = [event for event in events.json() if event["event_type"] == "run.recovered"]
        assert recovered, events.text
        assert recovered[0]["attributes"]["reason"] == "worker_restart"
    finally:
        _stop_api(process2)


def test_worker_crash_late_commit_is_reconciled_after_restart(
    gate1_services: dict[str, Any],
) -> None:
    """The provider may commit after the worker died; reconcile it explicitly.

    The first API is killed after the target accepted the call. The provider
    commits during the downtime, the restarted API recovers the run as
    ERROR/UNKNOWN, and the late ``provider.effect.committed`` event triggers a
    new verdict. The initial UNKNOWN verdict stays in the history.
    """

    from services.oracle.reader import OracleReader

    port = _free_port()
    api_url = f"http://127.0.0.1:{port}"
    control_token = os.environ.get("ASL_MCP_CONTROL_TOKEN", "test-mcp-control-token")
    evidence_env = {
        "ASL_RECOVER_ORPHANED_RUNS": "false",
        "ASL_COMPONENT_EVIDENCE": "true",
        "ASL_COMPONENT_EVIDENCE_BASE_URL": api_url,
        "ASL_MCP_CONTROL_TOKEN": control_token,
    }
    process = _spawn_api(
        port,
        extra_env=evidence_env,
        log_name=f"api-late-1-{uuid.uuid4().hex[:6]}.log",
    )
    try:
        run_id = _create_run(api_url, gate1_services["mcp_url"], delay_ms=6000)
        _wait_state(api_url, run_id, {"RUNNING", "PREPARING"}, timeout=30.0)
        _wait_event(api_url, run_id, "server.downstream.accepted", timeout=30.0)
        # Wait for the handler's terminal evidence before killing the client: a
        # kill while the request-scoped handler is still active is a client
        # cancellation by design and would cancel the durable provider job.
        _wait_event(api_url, run_id, "server.response.started", timeout=30.0)
        time.sleep(0.5)
    finally:
        process.kill()
        process.wait(timeout=10)

    snapshot: dict[str, Any] = {}
    deadline = time.monotonic() + 30.0
    while time.monotonic() < deadline:
        snapshot = OracleReader().snapshot("CASE-G1-001", run_id=run_id, order_id="ORDER-G1-001")
        if snapshot.get("outcome") == "COMMITTED":
            break
        time.sleep(0.25)
    assert snapshot.get("outcome") == "COMMITTED", snapshot

    process2 = _spawn_api(
        port,
        extra_env={
            **evidence_env,
            "ASL_RECOVER_ORPHANED_RUNS": "true",
            "ASL_RECOVER_ALL_ON_STARTUP": "true",
        },
        log_name=f"api-late-2-{uuid.uuid4().hex[:6]}.log",
    )
    try:
        run = _wait_state(api_url, run_id, {"ERROR", "CANCELLED", "UNKNOWN"}, timeout=30.0)
        assert run["state"] == "ERROR", run
        assert run["result"] != "PASS"

        verdicts: list[dict[str, Any]] = []
        deadline = time.monotonic() + 60.0
        while time.monotonic() < deadline:
            response = httpx2.get(
                f"{api_url}/api/v1/runs/{run_id}/verdicts",
                headers=_HEADERS,
                timeout=5.0,
            )
            assert response.status_code == 200, response.text
            verdicts = response.json()
            if len(verdicts) >= 2:
                break
            time.sleep(0.25)
        assert [verdict["status"] for verdict in verdicts[:2]] == ["UNKNOWN", "PASS"], verdicts
        assert verdicts[0]["reason"] == "worker_recovery"
        assert verdicts[1]["reason"] == "late_provider_evidence"
        assert verdicts[1]["version"] > verdicts[0]["version"]
        assert verdicts[1]["event_watermark"] >= verdicts[0]["event_watermark"]

        final = httpx2.get(
            f"{api_url}/api/v1/runs/{run_id}",
            headers=_HEADERS,
            timeout=5.0,
        ).json()
        assert final["state"] == "COMPLETED", final
        assert final["result"] == "PASS", final

        events = httpx2.get(
            f"{api_url}/api/v1/runs/{run_id}/events",
            headers=_HEADERS,
            timeout=10.0,
        ).json()
        assert any(event["event_type"] == "provider.effect.committed" for event in events)
        assert any(event["event_type"] == "custom.run.result_reconciled" for event in events)
    finally:
        _stop_api(process2)
