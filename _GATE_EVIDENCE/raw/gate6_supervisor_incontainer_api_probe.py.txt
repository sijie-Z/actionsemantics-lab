"""Gate 6 supervisor in-container API probe (runs inside the asl-g6sup api container).

Introspects build_app().routes and probes the live API on 127.0.0.1:8080.
Exit code 0 only if every assertion passes.
"""

from __future__ import annotations

import json
import re
import sys
import uuid
from typing import Any

import httpx2

import os

BASE = "http://127.0.0.1:8080"
DUMMY_ID = str(uuid.uuid4())
FAILURES: list[str] = []
RESULTS: list[dict[str, Any]] = []


def record(name: str, ok: bool, detail: Any) -> None:
    RESULTS.append({"check": name, "result": "PASS" if ok else "FAIL", "detail": detail})
    if not ok:
        FAILURES.append(f"{name}: {detail}")


def concrete_path(path: str) -> str:
    return re.sub(r"\{[^}]+\}", DUMMY_ID, path)


def main() -> int:
    from services.api.app import build_app

    app = build_app()
    bearer: set[tuple[str, str]] = set()
    internal: set[tuple[str, str]] = set()
    registered: set[str] = set()
    for route in app.routes:
        path = getattr(route, "path", "")
        methods = getattr(route, "methods", None)
        if not path or not methods:
            continue
        registered.add(path)
        for method in methods:
            if method in {"HEAD", "OPTIONS"} or path == "/health":
                continue
            if path.startswith("/internal/"):
                internal.add((method, path))
            else:
                bearer.add((method, path))

    record("/docs absent from route table", "/docs" not in registered, sorted(registered))
    record("/redoc absent from route table", "/redoc" not in registered, None)
    record(
        "/openapi.json absent from route table",
        "/openapi.json" not in registered,
        None,
    )
    record(
        "GET /api/v1/fault-plans/support registered under bearer auth",
        ("GET", "/api/v1/fault-plans/support") in bearer,
        sorted(bearer),
    )
    record(
        "internal route set is exactly the two capability routes",
        internal
        == {
            ("POST", "/internal/run-events/{run_id}"),
            ("POST", "/internal/run-proxy/{run_id}/mcp"),
        },
        sorted(internal),
    )
    record("route matrix is non-empty", len(bearer) > 0, len(bearer))

    client = httpx2.Client(base_url=BASE, timeout=15.0, trust_env=False)
    for method, path in sorted(bearer):
        concrete = concrete_path(path)
        without = client.request(method, concrete, json={})
        record(
            f"{method} {path} without credential -> 401",
            without.status_code == 401,
            {"status": without.status_code, "body": without.text[:120]},
        )
        wrong = client.request(
            method, concrete, headers={"Authorization": "Bearer wrong"}, json={}
        )
        record(
            f"{method} {path} with invalid bearer -> 401",
            wrong.status_code == 401,
            {"status": wrong.status_code, "body": wrong.text[:120]},
        )

    for method, path in sorted(internal):
        concrete = concrete_path(path)
        if "run-proxy" in path:
            missing = client.post(concrete, json={})
            invalid = client.post(
                concrete,
                params={
                    "asl_proxy_token": "gate6-supervisor-capability-secret-0123456789abcdef"
                },
                json={},
            )
        else:
            payload = {"event_type": "server.downstream.accepted", "attributes": {}}
            missing = client.post(concrete, json=payload)
            invalid = client.post(
                concrete,
                headers={"x-asl-component-token": "wrong"},
                json=payload,
            )
        record(
            f"{method} {path} without capability -> 401",
            missing.status_code == 401,
            {"status": missing.status_code, "body": missing.text[:120]},
        )
        record(
            f"{method} {path} with invalid capability -> 401",
            invalid.status_code == 401,
            {"status": invalid.status_code, "body": invalid.text[:120]},
        )

    health = client.get("/health")
    text = health.text.lower()
    record(
        "/health -> 200 without credentials",
        health.status_code == 200,
        {"status": health.status_code, "body": health.text[:120]},
    )
    record(
        "/health body carries no token/password/secret",
        "token" not in text and "password" not in text and "secret" not in text,
        health.text[:200],
    )
    for path in ("/docs", "/redoc", "/openapi.json"):
        response = client.get(path)
        record(
            f"{path} -> 404",
            response.status_code == 404,
            {"status": response.status_code},
        )
    client.close()
    print(json.dumps({"results": RESULTS, "failures": FAILURES}, indent=2))
    return 0 if not FAILURES else 1


if __name__ == "__main__":
    sys.exit(main())
