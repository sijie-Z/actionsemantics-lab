"""Gate 6 supervisor credential scan for logs/reports/HTML.

Scans the given files for the documented local placeholder credentials.
Only ``asl_proxy_token=[redacted]`` is permitted for capability values.
Exit code 0 means no clear-text credential was found.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

SECRETS = [
    "local-only-generate-a-random-32-byte-secret",  # ASL_CONTROL_API_TOKEN
    "local-only-generate-a-different-random-32-byte-secret",  # ASL_UI_BOOTSTRAP_TOKEN
    "local-only-generate-another-random-32-byte-secret",  # ASL_SESSION_SECRET
    "local-only-payment-internal-token",  # ASL_PAYMENT_INTERNAL_TOKEN
    "local-only-payment-evidence-token",  # ASL_PAYMENT_EVIDENCE_TOKEN
    "local-only-oracle-http-token",  # ASL_ORACLE_HTTP_TOKEN
    "local-only-replace-with-32-random-bytes",  # PAYMENT_IDEMPOTENCY_HMAC_SECRET
    "local-only-change-me",  # postgres superuser/bootstrap password
    "local-control-only-change-me",
    "local-business-only-change-me",
    "local-payment-only-change-me",
    "local-oracle-only-change-me",
    "local-sandbox-only-change-me",
    "local-run-admin-only-change-me",
    # Supervisor canary sent as an invalid run-proxy capability; must be redacted.
    "gate6-supervisor-capability-secret-0123456789abcdef",
]

PROXY_TOKEN = re.compile(r"asl_proxy_token=([^&\s\"']+)")


def scan(path: Path) -> list[str]:
    failures: list[str] = []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return [f"{path}: file not found"]
    for secret in SECRETS:
        count = text.count(secret)
        if count:
            failures.append(f"{path}: found {count} occurrence(s) of secret {secret!r}")
    for match in PROXY_TOKEN.finditer(text):
        value = match.group(1)
        if value != "[redacted]":
            failures.append(
                f"{path}: clear-text asl_proxy_token value {value!r} at offset {match.start()}"
            )
    return failures


def main(argv: list[str]) -> int:
    failures: list[str] = []
    for raw in argv:
        failures.extend(scan(Path(raw)))
    if failures:
        for failure in failures:
            print(f"FAIL: {failure}")
        return 1
    print(f"PASS: no clear-text credential in {len(argv)} file(s)")
    print("asl_proxy_token values: all [redacted] (or no occurrences)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
