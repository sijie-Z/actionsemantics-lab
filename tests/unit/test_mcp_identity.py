"""Identity metadata is non-sensitive, namespaced, and validated on read."""

from __future__ import annotations

import pytest

from services.runtime.mcp_identity import (
    ATTEMPT_ID_KEY,
    LOGICAL_ACTION_ID_KEY,
    REQUEST_RECORD_ID_KEY,
    RUN_ID_KEY,
    identity_from_meta,
    identity_meta,
)

pytestmark = pytest.mark.unit


def test_identity_meta_uses_namespaced_non_empty_strings() -> None:
    meta = identity_meta(
        run_id="run-1",
        logical_action_id="la-1",
        attempt_id="attempt-1",
        request_record_id="record-1",
    )
    assert meta == {
        RUN_ID_KEY: "run-1",
        LOGICAL_ACTION_ID_KEY: "la-1",
        ATTEMPT_ID_KEY: "attempt-1",
        REQUEST_RECORD_ID_KEY: "record-1",
    }


def test_identity_meta_drops_missing_and_blank_values() -> None:
    assert identity_meta(run_id="  ", attempt_id=None) == {}
    assert identity_meta(run_id=123, attempt_id=" attempt-1 ") == {  # type: ignore[arg-type]
        ATTEMPT_ID_KEY: "attempt-1"
    }


def test_identity_from_meta_tolerates_unknown_shapes() -> None:
    assert identity_from_meta(None) == {
        "run_id": None,
        "logical_action_id": None,
        "attempt_id": None,
        "request_record_id": None,
    }
    assert identity_from_meta({"asl/run_id": 7, "other": "x"})["run_id"] is None
    parsed = identity_from_meta({RUN_ID_KEY: " run-1 ", REQUEST_RECORD_ID_KEY: "record-1"})
    assert parsed["run_id"] == "run-1"
    assert parsed["request_record_id"] == "record-1"


def test_identity_metadata_never_carries_capabilities() -> None:
    meta = identity_meta(run_id="run-1", attempt_id="attempt-1")
    joined = " ".join(f"{key}={value}" for key, value in meta.items())
    assert "token" not in joined.lower()
    assert "capability" not in joined.lower()
