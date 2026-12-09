"""Unit tests for the standalone proxy's evidence forwarder."""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, ClassVar

import pytest

from services.proxy.evidence import (
    EvidenceForwarder,
    configured_evidence_target,
    valid_run_id,
)

RUN_ID = "11111111-1111-4111-8111-111111111111"


class _Recorder(BaseHTTPRequestHandler):
    requests: ClassVar[list[tuple[str, str, str]]] = []
    lock = threading.Lock()

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length).decode("utf-8")
        with self.lock:
            self.requests.append((self.path, self.headers.get("Authorization", ""), body))
        self.send_response(202)
        self.end_headers()

    def log_message(self, *_args: Any) -> None:
        return


@pytest.fixture()
def recorder() -> Any:
    _Recorder.requests = []
    server = HTTPServer(("127.0.0.1", 0), _Recorder)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server, _Recorder
    finally:
        server.shutdown()
        server.server_close()


def _wait_for(predicate: Any, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return False


def test_forwarder_posts_run_scoped_event(recorder: Any) -> None:
    server, recorder_cls = recorder
    base = f"http://127.0.0.1:{server.server_port}"
    forwarder = EvidenceForwarder(base, "evidence-token")
    try:
        event = {"event_type": "proxy.request.received", "attributes": {"method": "tools/call"}}
        forwarder.submit(RUN_ID, event)
        assert _wait_for(lambda: bool(recorder_cls.requests)), "no evidence request arrived"
    finally:
        forwarder.close()
    path, authorization, body = recorder_cls.requests[0]
    assert path == f"/internal/runs/{RUN_ID}/proxy-events"
    assert authorization == "Bearer evidence-token"
    assert json.loads(body) == event


def test_multiple_events_preserve_order(recorder: Any) -> None:
    server, recorder_cls = recorder
    base = f"http://127.0.0.1:{server.server_port}"
    forwarder = EvidenceForwarder(base, "token")
    try:
        for index in range(5):
            forwarder.submit(
                RUN_ID,
                {"event_type": "proxy.request.received", "attributes": {"n": index}},
            )
        assert _wait_for(lambda: len(recorder_cls.requests) >= 5), "events missing"
    finally:
        forwarder.close()
    bodies = [json.loads(body) for _path, _auth, body in recorder_cls.requests]
    assert [event["attributes"]["n"] for event in bodies] == [0, 1, 2, 3, 4]


def test_configured_target_requires_both_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ASL_PROXY_EVIDENCE_URL", raising=False)
    monkeypatch.delenv("ASL_PROXY_EVIDENCE_TOKEN", raising=False)
    assert configured_evidence_target() is None
    monkeypatch.setenv("ASL_PROXY_EVIDENCE_URL", "http://api:8000/")
    assert configured_evidence_target() is None
    monkeypatch.setenv("ASL_PROXY_EVIDENCE_TOKEN", "token")
    assert configured_evidence_target() == ("http://api:8000", "token")


def test_valid_run_id_normalises_and_rejects() -> None:
    assert valid_run_id(RUN_ID) == RUN_ID
    assert valid_run_id(RUN_ID.upper()) == RUN_ID
    assert valid_run_id(None) is None
    assert valid_run_id("") is None
    assert valid_run_id("not-a-uuid") is None
