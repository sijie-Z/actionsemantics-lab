"""Oracle adapter registry (P1 / FR-044).

Selection is controlled by ``ASL_ORACLE_ADAPTER``:

- ``postgres`` (default): existing read-only PostgreSQL reader;
- ``http``: optional local-only HTTP oracle adapter.
"""

from __future__ import annotations

import os

from services.oracle.base import OracleAdapter
from services.oracle.http_adapter import HttpOracleAdapter
from services.oracle.reader import PostgresOracleAdapter

SUPPORTED_ADAPTERS = ("postgres", "http")


def get_oracle_adapter(adapter_name: str | None = None) -> OracleAdapter:
    """Return the configured Oracle adapter.

    Unknown adapter names fail loudly instead of silently falling back, so a
    typo cannot quietly change the evidence source.
    """
    raw_name = (
        adapter_name if adapter_name is not None else os.environ.get("ASL_ORACLE_ADAPTER", "")
    )
    name = raw_name.strip().lower() or "postgres"
    if name == "postgres":
        return PostgresOracleAdapter()
    if name == "http":
        return HttpOracleAdapter()
    supported = ", ".join(SUPPORTED_ADAPTERS)
    raise ValueError(f"Unknown ASL_ORACLE_ADAPTER={raw_name!r}; expected one of: {supported}")
