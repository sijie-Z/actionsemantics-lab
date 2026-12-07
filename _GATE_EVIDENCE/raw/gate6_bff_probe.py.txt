"""Gate 6 probe: BFF login CSRF, session cookie flags, mutation guard, target policy."""

from __future__ import annotations

import sys
import uuid

import httpx2

BASE = "http://127.0.0.1:13002"
BOOTSTRAP = "local-only-generate-a-different-random-32-byte-secret"
CSRF = "gate6-bff-probe-csrf-token"
failures: list[str] = []
lines: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    lines.append(f"{'PASS' if condition else 'FAIL'} {label} {detail}".rstrip())
    if not condition:
        failures.append(label)


def login_headers(**extra: str) -> dict[str, str]:
    headers = {
        "origin": BASE,
        "sec-fetch-site": "same-origin",
        "content-type": "application/json",
        "x-asl-csrf": CSRF,
        "cookie": f"asl_login_csrf={CSRF}",
    }
    headers.update(extra)
    return headers


with httpx2.Client(base_url=BASE, timeout=20.0) as client:
    missing_csrf = client.post(
        "/api/auth/login",
        headers={
            "origin": BASE,
            "sec-fetch-site": "same-origin",
            "content-type": "application/json",
            "cookie": f"asl_login_csrf={CSRF}",
        },
        json={"bootstrap_token": BOOTSTRAP},
    )
    check("login without CSRF rejected", missing_csrf.status_code == 403, str(missing_csrf.status_code))

    mismatched = client.post(
        "/api/auth/login",
        headers=login_headers(**{"x-asl-csrf": "different"}),
        json={"bootstrap_token": BOOTSTRAP},
    )
    check("login with mismatched CSRF rejected", mismatched.status_code == 403, str(mismatched.status_code))

    null_origin = client.post(
        "/api/auth/login", headers=login_headers(origin="null"), json={"bootstrap_token": BOOTSTRAP}
    )
    check("login with Origin: null rejected", null_origin.status_code == 403)

    wrong_origin = client.post(
        "/api/auth/login",
        headers=login_headers(origin="http://evil.example"),
        json={"bootstrap_token": BOOTSTRAP},
    )
    check("login with wrong Origin rejected", wrong_origin.status_code == 403)

    no_fetch = client.post(
        "/api/auth/login",
        headers=login_headers(**{"sec-fetch-site": ""}),
        json={"bootstrap_token": BOOTSTRAP},
    )
    check("login without same-origin Fetch Metadata rejected", no_fetch.status_code == 403)

    bad_host = client.post(
        "/api/auth/login",
        headers=login_headers(**{"host": "evil.example"}),
        json={"bootstrap_token": BOOTSTRAP},
    )
    check("login with non-allowlisted Host rejected", bad_host.status_code == 400, str(bad_host.status_code))

    wrong_token = client.post(
        "/api/auth/login", headers=login_headers(), json={"bootstrap_token": "wrong"}
    )
    check("login with wrong bootstrap token rejected", wrong_token.status_code == 401)

    login = client.post(
        "/api/auth/login", headers=login_headers(), json={"bootstrap_token": BOOTSTRAP}
    )
    check("login succeeds", login.status_code == 200, str(login.status_code))
    set_cookies = login.headers.get_list("set-cookie")
    session_cookie = next((item for item in set_cookies if item.startswith("asl_session=")), "")
    check("session cookie is HttpOnly", "HttpOnly" in session_cookie)
    check("session cookie is SameSite=Strict", "samesite=strict" in session_cookie.lower())
    check("session cookie Path=/", "Path=/" in session_cookie)
    check("session cookie Max-Age<=8h", "Max-Age=28800" in session_cookie)
    check("session cookie not Secure on HTTP", "Secure" not in session_cookie)
    check("login response is no-store", login.headers.get("cache-control") == "no-store")
    check(
        "login clears the pre-auth CSRF cookie",
        any(item.startswith("asl_login_csrf=;") and "Max-Age=0" in item for item in set_cookies),
    )
    body = login.json()
    csrf = body.get("csrf", "")
    check("session CSRF returned", isinstance(csrf, str) and len(csrf) >= 32)

    mutation_headers = {"origin": BASE, "sec-fetch-site": "same-origin"}
    no_mutation_csrf = client.post(
        "/api/control/projects", headers=mutation_headers, json={"name": "blocked"}
    )
    check("mutation without X-ASL-CSRF rejected", no_mutation_csrf.status_code == 403)

    wrong_csrf = client.post(
        "/api/control/projects",
        headers={**mutation_headers, "x-asl-csrf": "different"},
        json={"name": "blocked"},
    )
    check("mutation with wrong X-ASL-CSRF rejected", wrong_csrf.status_code == 403)

    wrong_origin_mutation = client.post(
        "/api/control/projects",
        headers={**mutation_headers, "origin": "http://evil.example", "x-asl-csrf": csrf},
        json={"name": "blocked"},
    )
    check("mutation with wrong Origin rejected", wrong_origin_mutation.status_code == 403)

    project = client.post(
        "/api/control/projects",
        headers={**mutation_headers, "x-asl-csrf": csrf},
        json={"name": f"gate6-probe-{uuid.uuid4().hex[:8]}"},
    )
    check("authenticated mutation succeeds", project.status_code == 201, project.text[:200])
    check("mutation response is no-store", project.headers.get("cache-control") == "no-store")

    project_id = project.json()["id"]
    simulator = client.post(
        "/api/control/targets",
        headers={**mutation_headers, "x-asl-csrf": csrf},
        json={
            "project_id": project_id,
            "name": "payment-simulator",
            "endpoint": "http://payment_simulator:58002/mcp",
            "protocol_profile": "mcp-http-2026-07-28",
        },
    )
    # Compose's host allowlist already excludes payment_simulator; the
    # origin denylist in target_policy additionally blocks host-run setups.
    check(
        "payment simulator target rejected",
        simulator.status_code == 400,
        f"{simulator.status_code} {simulator.text[:120]}",
    )

    metadata = client.post(
        "/api/control/targets",
        headers={**mutation_headers, "x-asl-csrf": csrf},
        json={
            "project_id": project_id,
            "name": "metadata",
            "endpoint": "http://169.254.169.254/mcp",
            "protocol_profile": "mcp-http-2026-07-28",
        },
    )
    check("metadata target rejected", metadata.status_code == 400, str(metadata.status_code))

    runs = client.get("/api/control/runs")
    check("authenticated read succeeds", runs.status_code == 200, str(runs.status_code))

    html = client.get("/")
    check("home HTML does not contain the control bearer", "local-only-generate-a-random" not in html.text)
    check("home HTML does not contain the bootstrap token", BOOTSTRAP not in html.text)

print("\n".join(lines))
if failures:
    print(f"FAILURES: {failures}", file=sys.stderr)
    raise SystemExit(1)
raise SystemExit(0)
