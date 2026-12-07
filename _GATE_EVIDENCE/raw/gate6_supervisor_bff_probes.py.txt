"""Gate 6 supervisor BFF/session live probes against the asl-g6sup web container.

Run from the clone with the clone venv: uv run python <this file>
"""

from __future__ import annotations

import json
import os
import sys
import uuid
from pathlib import Path
from typing import Any

import httpx2

BASE = os.environ.get("BFF_BASE", "http://127.0.0.1:13003")
ORIGIN = os.environ.get("BFF_ORIGIN", "http://127.0.0.1:13003")
BOOTSTRAP = os.environ.get(
    "UI_BOOTSTRAP_TOKEN", "local-only-generate-a-different-random-32-byte-secret"
)
ARTIFACTS = os.environ.get("ARTIFACTS_DIR", ".")

RESULTS: list[dict[str, Any]] = []
FAILURES: list[str] = []


def record(name: str, ok: bool, detail: Any) -> None:
    RESULTS.append({"check": name, "result": "PASS" if ok else "FAIL", "detail": detail})
    if not ok:
        FAILURES.append(f"{name}: {detail}")


def base_headers(**extra: str) -> dict[str, str]:
    headers = {
        "Origin": ORIGIN,
        "Sec-Fetch-Site": "same-origin",
        "Content-Type": "application/json",
    }
    headers.update(extra)
    return headers


def cookie_value(response: httpx2.Response, name: str) -> str | None:
    for raw in response.headers.get_list("set-cookie"):
        if raw.startswith(f"{name}="):
            return raw
    return None


def parse_cookie_attrs(raw: str) -> dict[str, str]:
    # "name=value; Path=/; Max-Age=28800; HttpOnly; SameSite=strict"
    parts = [piece.strip() for piece in raw.split(";")]
    attrs: dict[str, str] = {}
    first = parts[0]
    if "=" in first:
        key, _, value = first.partition("=")
        attrs[key.strip()] = value
    for part in parts[1:]:
        key, sep, value = part.partition("=")
        attrs[key.strip().lower()] = value if sep else "true"
    return attrs


def parse_error(response: httpx2.Response) -> str:
    try:
        body = response.json()
    except Exception:  # noqa: BLE001
        return response.text[:200]
    return str(body.get("code") or body)


def main() -> int:
    login_csrf = uuid.uuid4().hex + uuid.uuid4().hex
    client = httpx2.Client(
        base_url=BASE, timeout=15.0, follow_redirects=False, trust_env=False
    )

    # --- 1. Login CSRF ---
    no_csrf = client.post(
        "/api/auth/login",
        headers=base_headers(
            Cookie=f"asl_login_csrf={login_csrf}",
        ),
        content=json.dumps({"bootstrap_token": BOOTSTRAP}),
    )
    record(
        "login without x-asl-csrf -> 403 BAD_CSRF",
        no_csrf.status_code == 403 and parse_error(no_csrf) == "BAD_CSRF",
        {"status": no_csrf.status_code, "code": parse_error(no_csrf)},
    )

    mismatch = client.post(
        "/api/auth/login",
        headers=base_headers(
            Cookie=f"asl_login_csrf={login_csrf}",
            **{"x-asl-csrf": "wrong-value"},
        ),
        content=json.dumps({"bootstrap_token": BOOTSTRAP}),
    )
    record(
        "login with mismatched cookie/header CSRF -> 403 BAD_CSRF",
        mismatch.status_code == 403 and parse_error(mismatch) == "BAD_CSRF",
        {"status": mismatch.status_code, "code": parse_error(mismatch)},
    )

    # --- 2. Origin / Fetch Metadata / Host ---
    null_origin = client.post(
        "/api/auth/login",
        headers={
            "Origin": "null",
            "Sec-Fetch-Site": "same-origin",
            "Content-Type": "application/json",
            "Cookie": f"asl_login_csrf={login_csrf}",
            "x-asl-csrf": login_csrf,
        },
        content=json.dumps({"bootstrap_token": BOOTSTRAP}),
    )
    record(
        "login Origin: null -> 403 BAD_ORIGIN",
        null_origin.status_code == 403 and parse_error(null_origin) == "BAD_ORIGIN",
        {"status": null_origin.status_code, "code": parse_error(null_origin)},
    )

    wrong_origin = client.post(
        "/api/auth/login",
        headers={
            "Origin": "http://evil.example",
            "Sec-Fetch-Site": "same-origin",
            "Content-Type": "application/json",
            "Cookie": f"asl_login_csrf={login_csrf}",
            "x-asl-csrf": login_csrf,
        },
        content=json.dumps({"bootstrap_token": BOOTSTRAP}),
    )
    record(
        "login wrong Origin -> 403 BAD_ORIGIN",
        wrong_origin.status_code == 403 and parse_error(wrong_origin) == "BAD_ORIGIN",
        {"status": wrong_origin.status_code, "code": parse_error(wrong_origin)},
    )

    missing_fetch = client.post(
        "/api/auth/login",
        headers={
            "Origin": ORIGIN,
            "Content-Type": "application/json",
            "Cookie": f"asl_login_csrf={login_csrf}",
            "x-asl-csrf": login_csrf,
        },
        content=json.dumps({"bootstrap_token": BOOTSTRAP}),
    )
    record(
        "login missing Sec-Fetch-Site -> 403 BAD_FETCH_METADATA",
        missing_fetch.status_code == 403
        and parse_error(missing_fetch) == "BAD_FETCH_METADATA",
        {"status": missing_fetch.status_code, "code": parse_error(missing_fetch)},
    )

    bad_host = client.post(
        "/api/auth/login",
        headers=base_headers(
            Host="evil.example",
            Cookie=f"asl_login_csrf={login_csrf}",
            **{"x-asl-csrf": login_csrf},
        ),
        content=json.dumps({"bootstrap_token": BOOTSTRAP}),
    )
    record(
        "login non-allowlisted Host -> 400 BAD_HOST",
        bad_host.status_code == 400 and parse_error(bad_host) == "BAD_HOST",
        {"status": bad_host.status_code, "code": parse_error(bad_host)},
    )

    # --- 3. Successful login and session cookie ---
    login = client.post(
        "/api/auth/login",
        headers=base_headers(
            Cookie=f"asl_login_csrf={login_csrf}",
            **{"x-asl-csrf": login_csrf},
        ),
        content=json.dumps({"bootstrap_token": BOOTSTRAP}),
    )
    record(
        "valid login -> 200",
        login.status_code == 200,
        {"status": login.status_code, "body": login.text[:200]},
    )
    login_body = login.json() if login.status_code == 200 else {}
    session_csrf = str(login_body.get("csrf") or "")
    record(
        "login response Cache-Control: no-store",
        login.headers.get("cache-control") == "no-store",
        {"cache-control": login.headers.get("cache-control")},
    )
    record(
        "login response returns session CSRF",
        len(session_csrf) >= 32,
        {"length": len(session_csrf)},
    )
    raw_session = cookie_value(login, "asl_session") or ""
    session_attrs = parse_cookie_attrs(raw_session) if raw_session else {}
    record("login sets asl_session", bool(raw_session), raw_session)
    record(
        "asl_session HttpOnly",
        session_attrs.get("httponly") == "true",
        session_attrs,
    )
    record(
        "asl_session SameSite=Strict",
        session_attrs.get("samesite", "").lower() == "strict",
        session_attrs,
    )
    record("asl_session Path=/", session_attrs.get("path") == "/", session_attrs)
    try:
        max_age = int(session_attrs.get("max-age", "-1"))
    except ValueError:
        max_age = -1
    record(
        "asl_session Max-Age <= 28800",
        0 < max_age <= 28800,
        {"max-age": session_attrs.get("max-age")},
    )
    record(
        "asl_session no Secure on HTTP",
        "secure" not in session_attrs,
        {"secure_present": "secure" in session_attrs},
    )
    raw_login_csrf_cookie = cookie_value(login, "asl_login_csrf") or ""
    csrf_attrs = parse_cookie_attrs(raw_login_csrf_cookie) if raw_login_csrf_cookie else {}
    record(
        "login clears pre-auth CSRF cookie (Max-Age=0)",
        raw_login_csrf_cookie != "" and csrf_attrs.get("max-age") == "0",
        {"cookie": raw_login_csrf_cookie},
    )
    session_cookie = f"asl_session={session_attrs.get('asl_session', '')}"
    # Authenticated requests below set cookies explicitly; clear the jar so the
    # client cannot add duplicate Cookie headers.
    client.cookies.clear()

    # --- 4. Authenticated mutations ---
    def mutation(headers: dict[str, str], name: str) -> httpx2.Response:
        return client.post(
            "/api/control/projects",
            headers=headers,
            content=json.dumps({"name": name}),
        )

    authed = {
        "Cookie": session_cookie,
        "Origin": ORIGIN,
        "Sec-Fetch-Site": "same-origin",
        "Content-Type": "application/json",
    }
    no_mutation_csrf = mutation(dict(authed), "supervisor-probe-blocked-1")
    record(
        "authenticated mutation without X-ASL-CSRF -> 403 BAD_CSRF",
        no_mutation_csrf.status_code == 403
        and parse_error(no_mutation_csrf) == "BAD_CSRF",
        {"status": no_mutation_csrf.status_code, "code": parse_error(no_mutation_csrf)},
    )
    wrong_mutation_csrf = mutation(
        {**authed, "X-ASL-CSRF": "wrong-value"}, "supervisor-probe-blocked-2"
    )
    record(
        "authenticated mutation with wrong X-ASL-CSRF -> 403 BAD_CSRF",
        wrong_mutation_csrf.status_code == 403
        and parse_error(wrong_mutation_csrf) == "BAD_CSRF",
        {
            "status": wrong_mutation_csrf.status_code,
            "code": parse_error(wrong_mutation_csrf),
        },
    )
    wrong_mutation_origin = mutation(
        {**authed, "Origin": "http://evil.example", "X-ASL-CSRF": session_csrf},
        "supervisor-probe-blocked-3",
    )
    record(
        "authenticated mutation with wrong Origin -> 403 BAD_ORIGIN",
        wrong_mutation_origin.status_code == 403
        and parse_error(wrong_mutation_origin) == "BAD_ORIGIN",
        {
            "status": wrong_mutation_origin.status_code,
            "code": parse_error(wrong_mutation_origin),
        },
    )
    missing_mutation_fetch = mutation(
        {
            "Cookie": session_cookie,
            "Origin": ORIGIN,
            "Content-Type": "application/json",
            "X-ASL-CSRF": session_csrf,
        },
        "supervisor-probe-blocked-4",
    )
    record(
        "authenticated mutation missing Sec-Fetch-Site -> 403 BAD_FETCH_METADATA",
        missing_mutation_fetch.status_code == 403
        and parse_error(missing_mutation_fetch) == "BAD_FETCH_METADATA",
        {
            "status": missing_mutation_fetch.status_code,
            "code": parse_error(missing_mutation_fetch),
        },
    )
    valid_mutation = mutation(
        {**authed, "X-ASL-CSRF": session_csrf},
        f"supervisor-probe-{uuid.uuid4().hex[:8]}",
    )
    record(
        "valid authenticated mutation -> 201",
        valid_mutation.status_code == 201,
        {"status": valid_mutation.status_code, "body": valid_mutation.text[:200]},
    )
    record(
        "mutation response Cache-Control: no-store",
        valid_mutation.headers.get("cache-control") == "no-store",
        {"cache-control": valid_mutation.headers.get("cache-control")},
    )

    # --- 5. HTML report through the BFF ---
    runs_response = client.get(
        "/api/control/runs",
        headers={"Cookie": session_cookie, "Accept": "application/json"},
    )
    run_id = None
    if runs_response.status_code == 200:
        payload = runs_response.json()
        runs = payload.get("items") if isinstance(payload, dict) else payload
        if isinstance(runs, list) and runs:
            run_id = str(runs[0].get("id") or runs[0].get("run_id"))
    report = None
    report_headers: dict[str, str] = {}
    if run_id:
        report = client.get(
            f"/api/control/runs/{run_id}/report",
            params={"format": "html"},
            headers={"Cookie": session_cookie, "Accept": "text/html"},
        )
        if report.status_code == 200:
            Path(os.path.join(ARTIFACTS, "exported_report.html")).write_bytes(report.content)
        json_report = client.get(
            f"/api/control/runs/{run_id}/report",
            headers={"Cookie": session_cookie, "Accept": "application/json"},
        )
        if json_report.status_code == 200:
            Path(os.path.join(ARTIFACTS, "exported_report.json")).write_bytes(
                json_report.content
            )
        report_headers = {
            "status": str(report.status_code),
            "content-type": report.headers.get("content-type", ""),
            "content-security-policy": report.headers.get(
                "content-security-policy", ""
            ),
            "x-frame-options": report.headers.get("x-frame-options", ""),
            "cache-control": report.headers.get("cache-control", ""),
        }
        csp = report_headers["content-security-policy"].lower()
        record(
            "BFF HTML report -> 200 text/html",
            report.status_code == 200
            and "text/html" in report_headers["content-type"],
            report_headers,
        )
        record(
            "BFF HTML report CSP present",
            "default-src" in csp,
            report_headers,
        )
        record(
            "BFF HTML report X-Frame-Options: DENY",
            report_headers["x-frame-options"].upper() == "DENY",
            report_headers,
        )
        record(
            "BFF HTML report Cache-Control: no-store",
            "no-store" in report_headers["cache-control"].lower(),
            report_headers,
        )
    else:
        record(
            "BFF HTML report probe has a run",
            False,
            {"runs_status": runs_response.status_code, "body": runs_response.text[:300]},
        )

    client.close()
    print(json.dumps({"results": RESULTS, "failures": FAILURES}, indent=2))
    return 0 if not FAILURES else 1


if __name__ == "__main__":
    sys.exit(main())
