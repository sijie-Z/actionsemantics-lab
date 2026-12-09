"""Standalone-proxy evidence forwarding to the Control API.

Product runs use the in-process proxy, whose ``event_sink`` writes directly to
the control event store. The standalone Compose proxy has no database access;
when ``ASL_PROXY_EVIDENCE_URL`` and ``ASL_PROXY_EVIDENCE_TOKEN`` are set, it
forwards ``proxy.*`` events for requests that carry an ``X-ASL-Run-Id`` header
to ``POST {url}/internal/runs/{run_id}/proxy-events``.

Forwarding is best-effort: a bounded queue, a daemon thread and a short timeout
keep the proxy's forwarding path independent of evidence availability. Dropped
events are counted and never block a request.
"""

from __future__ import annotations

import json
import os
import queue
import threading
import urllib.error
import urllib.request
from typing import Any
from uuid import UUID

EVIDENCE_URL_ENV = "ASL_PROXY_EVIDENCE_URL"
EVIDENCE_TOKEN_ENV = "ASL_PROXY_EVIDENCE_TOKEN"
RUN_ID_HEADER = "x-asl-run-id"
DEFAULT_QUEUE_SIZE = 1000
DEFAULT_TIMEOUT_SECONDS = 2.0

# Event types the proxy may emit; the ingest endpoint rejects anything else.
PROXY_EVENT_TYPES = frozenset(
    {
        "proxy.request.received",
        "proxy.request.rejected",
        "proxy.headers.validated",
        "proxy.body.parsed",
        "proxy.header_body.mismatch",
        "proxy.upstream.request.started",
        "proxy.response.first_byte",
        "proxy.response.completed",
        "proxy.response.dropped",
        "proxy.client_stream.closed",
        "proxy.upstream.abort.requested",
        "proxy.fault.fired",
    }
)


def configured_evidence_target() -> tuple[str, str] | None:
    """Return ``(base_url, token)`` when both env vars are configured."""
    url = os.environ.get(EVIDENCE_URL_ENV, "").strip().rstrip("/")
    token = os.environ.get(EVIDENCE_TOKEN_ENV, "").strip()
    if not url or not token:
        return None
    return url, token


def valid_run_id(value: str | None) -> str | None:
    """Return the canonical UUID string, or None for a missing/invalid header."""
    if not value:
        return None
    try:
        return str(UUID(value))
    except (ValueError, AttributeError, TypeError):
        return None


class EvidenceForwarder:
    """Best-effort, non-blocking forwarder for one proxy instance."""

    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        queue_size: int = DEFAULT_QUEUE_SIZE,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._token = token
        self._timeout = timeout
        self._queue: queue.Queue[tuple[str, dict[str, Any]] | None] = queue.Queue(
            maxsize=queue_size
        )
        self.dropped = 0
        self._thread = threading.Thread(
            target=self._run, name="proxy-evidence-forwarder", daemon=True
        )
        self._thread.start()

    def submit(self, run_id: str, event: dict[str, Any]) -> None:
        try:
            self._queue.put_nowait((run_id, event))
        except queue.Full:
            self.dropped += 1

    def close(self) -> None:
        try:
            self._queue.put_nowait(None)
        except queue.Full:
            pass

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                return
            run_id, event = item
            body = json.dumps(event).encode("utf-8")
            request = urllib.request.Request(
                f"{self._base_url}/internal/runs/{run_id}/proxy-events",
                data=body,
                method="POST",
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self._token}",
                },
            )
            try:
                with urllib.request.urlopen(request, timeout=self._timeout):
                    pass
            except (urllib.error.URLError, TimeoutError, OSError):
                # Evidence forwarding must never break forwarding of the request.
                continue
