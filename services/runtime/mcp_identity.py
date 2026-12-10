"""Non-sensitive MCP request correlation carried in JSON-RPC ``params._meta``.

Run, logical-action, attempt and request-record identifiers are protocol
metadata, not business tool arguments. A target that does not understand them
simply ignores them; the Proxy and Harness fall back to request-record
correlation and never claim stronger linkage than they observed.

Component capability tokens are deliberately absent from this module: they are
delivered to the reference MCP server over the authenticated control channel
(``POST /internal/v1/run-context``), never through ``_meta`` or tool arguments.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

RUN_ID_KEY = "asl/run_id"
LOGICAL_ACTION_ID_KEY = "asl/logical_action_id"
ATTEMPT_ID_KEY = "asl/attempt_id"
REQUEST_RECORD_ID_KEY = "asl/request_record_id"

IDENTITY_KEYS = frozenset(
    {RUN_ID_KEY, LOGICAL_ACTION_ID_KEY, ATTEMPT_ID_KEY, REQUEST_RECORD_ID_KEY}
)


def _clean(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def identity_meta(
    *,
    run_id: str | None = None,
    logical_action_id: str | None = None,
    attempt_id: str | None = None,
    request_record_id: str | None = None,
) -> dict[str, str]:
    """Build the ``params._meta`` fragment for one MCP request.

    Only non-empty string values are emitted. The result contains no
    credentials and may be merged with the SDK's protocol-version keys.
    """

    candidates = {
        RUN_ID_KEY: run_id,
        LOGICAL_ACTION_ID_KEY: logical_action_id,
        ATTEMPT_ID_KEY: attempt_id,
        REQUEST_RECORD_ID_KEY: request_record_id,
    }
    return {key: value for key, value in ((k, _clean(v)) for k, v in candidates.items()) if value}


def identity_from_meta(meta: Any) -> dict[str, str | None]:
    """Read the known correlation keys from a request ``_meta`` mapping."""

    document: Mapping[str, Any] = meta if isinstance(meta, Mapping) else {}
    return {
        "run_id": _clean(document.get(RUN_ID_KEY)),
        "logical_action_id": _clean(document.get(LOGICAL_ACTION_ID_KEY)),
        "attempt_id": _clean(document.get(ATTEMPT_ID_KEY)),
        "request_record_id": _clean(document.get(REQUEST_RECORD_ID_KEY)),
    }
