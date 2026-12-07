"""Gate 6 probe: every non-health API route rejects anonymous/invalid credentials.

Runs inside the api container against the live uvicorn on 127.0.0.1:8080.
"""

from __future__ import annotations

import json
import re
import uuid

import httpx2

from services.api.app import build_app

BASE = "http://127.0.0.1:8080"
DUMMY = str(uuid.uuid4())


def concrete(path: str) -> str:
    return re.sub(r"\{[^}]+\}", DUMMY, path)


def main() -> int:
    routes = build_app(token="gate6-probe")
    bearer: set[tuple[str, str]] = set()
    internal: set[tuple[str, str]] = set()
    registered: set[str] = set()
    for route in routes.routes:
        path = getattr(route, "path", "")
        methods = getattr(route, "methods", None)
        if not path or not methods:
            continue
        registered.add(path)
        for method in methods:
            if method in {"HEAD", "OPTIONS"} or path == "/health":
                continue
            (internal if path.startswith("/internal/") else bearer).add((method, path))
    failures: list[str] = []
    samples: list[str] = []
    with httpx2.Client(base_url=BASE, timeout=10.0) as client:
        for method, path in sorted(bearer):
            for label, headers in (
                ("no-token", {}),
                ("wrong-token", {"Authorization": "Bearer wrong"}),
            ):
                status = client.request(method, concrete(path), headers=headers, json={}).status_code
                samples.append(f"{label} {method} {path} -> {status}")
                if status != 401:
                    failures.append(f"{label} {method} {path} -> {status}")
        for method, path in sorted(internal):
            if "run-proxy" in path:
                requests = [
                    ("no-capability", {}),
                    ("wrong-capability", {"params": {"asl_proxy_token": "wrong"}}),
                ]
            else:
                payload = {"event_type": "server.downstream.accepted", "attributes": {}}
                requests = [
                    ("no-capability", {"json": payload}),
                    (
                        "wrong-capability",
                        {"json": payload, "headers": {"x-asl-component-token": "wrong"}},
                    ),
                ]
            for label, kwargs in requests:
                status = client.post(concrete(path), **kwargs).status_code
                samples.append(f"{label} {method} {path} -> {status}")
                if status != 401:
                    failures.append(f"{label} {method} {path} -> {status}")
        health = client.get("/health")
        samples.append(f"health -> {health.status_code} {health.text}")
        lowered = health.text.lower()
        if health.status_code != 200 or any(
            word in lowered for word in ("token", "password", "secret")
        ):
            failures.append("health response is not clean")
        for path in ("/docs", "/redoc", "/openapi.json"):
            status = client.get(path).status_code
            samples.append(f"docs {path} -> {status}")
            if status != 404:
                failures.append(f"{path} -> {status}")
    for path in ("/docs", "/redoc", "/openapi.json"):
        if path in registered:
            failures.append(f"{path} is registered")
    print(
        json.dumps(
            {
                "bearer_routes": len(bearer),
                "internal_routes": sorted(f"{m} {p}" for m, p in internal),
                "failures": failures,
                "samples": samples,
            },
            indent=2,
        )
    )
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
