"""Every FastAPI route is documented and every documented route exists."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from services.api.app import build_app

ROOT = Path(__file__).resolve().parents[2]
OPENAPI = ROOT / "docs/04_api/openapi.yaml"
METHODS = {"get", "post", "put", "patch", "delete"}


@pytest.fixture(autouse=True)
def _database_env(monkeypatch: pytest.MonkeyPatch) -> None:
    # Building the app constructs a Repository but does not connect; a dummy
    # URL is enough for route introspection.
    monkeypatch.setenv("DATABASE_URL", "postgresql://user@127.0.0.1:9/none")


def _documented_routes() -> set[tuple[str, str]]:
    spec = yaml.safe_load(OPENAPI.read_text(encoding="utf-8"))
    documented: set[tuple[str, str]] = set()
    for path, item in (spec.get("paths") or {}).items():
        for method in item:
            if method.lower() in METHODS:
                documented.add((method.upper(), path))
    return documented


def _app_routes() -> set[tuple[str, str]]:
    app = build_app(token="test-control-token")
    routes: set[tuple[str, str]] = set()
    for route in app.routes:
        path = getattr(route, "path", "")
        methods = getattr(route, "methods", None)
        if not path or not methods:
            continue
        # The product API is served under /api/v1; the spec documents it
        # relative to the server base URL.
        normalized = path[len("/api/v1") :] if path.startswith("/api/v1/") else path
        for method in methods:
            if method in {"HEAD", "OPTIONS"}:
                continue
            routes.add((method, normalized))
    return routes


def test_app_routes_and_openapi_spec_are_in_sync() -> None:
    documented = _documented_routes()
    registered = _app_routes()
    assert registered == documented, {
        "undocumented_routes": sorted(registered - documented),
        "missing_routes": sorted(documented - registered),
    }
