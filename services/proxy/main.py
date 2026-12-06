"""Compose entrypoint for the protocol-aware proxy."""

from __future__ import annotations

import os

from services.proxy.app import build_proxy_app

app = build_proxy_app(
    os.environ["PROXY_UPSTREAM_URL"],
    mode=os.environ.get("PROXY_MODE", "strict"),
    protocol_profile=os.environ.get("PROXY_PROTOCOL_PROFILE") or None,
)
