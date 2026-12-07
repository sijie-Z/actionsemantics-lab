"""Scan tracked files for high-confidence secret patterns.

This is a release guard, not a replacement for GitHub secret scanning or a
dedicated scanner. It deliberately skips untracked scratch directories.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

PATTERNS = [
    ("github_pat", re.compile(r"github_pat_[A-Za-z0-9_]{20,}")),
    ("github_token", re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}")),
    ("aws_access_key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("aws_secret", re.compile(r"aws_secret_access_key\s*[:=]\s*['\"]?[A-Za-z0-9/+=]{40}")),
    ("private_key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
    ("slack_token", re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}")),
    ("stripe_live", re.compile(r"(?:sk|rk)_live_[A-Za-z0-9]{20,}")),
    ("google_api_key", re.compile(r"AIza[0-9A-Za-z_-]{35}")),
    ("openai_key", re.compile(r"sk-(?:proj-)?[A-Za-z0-9_-]{24,}")),
]

SKIP_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".zip", ".whl"}
MAX_BYTES = 2 * 1024 * 1024
PLACEHOLDER = re.compile(
    r"(?i)(local-only|change-me|generate-a|replace-with|example|dummy|placeholder|test-|not-real|hunter2|repeat\(|\[redacted\]|\{[A-Za-z_]+\}|process\.env)"
)
# Match env-style assignments only: the name must start a line or follow
# whitespace. This keeps the scan on `NAME=value` lines instead of matching
# redaction markers such as `?asl_proxy_token=[redacted]` inside strings.
PROJECT_SECRET = re.compile(
    r"(?i)(?:^|\s)(ASL_[A-Z0-9_]*(?:TOKEN|SECRET)|PAYMENT_IDEMPOTENCY_HMAC_SECRET|POSTGRES_PASSWORD)\s*=\s*([^\s#]+)"
)
DB_URL = re.compile(r"postgresql(?:\+psycopg)?://[^:\s]+:([^@\s]+)@")


def tracked_files() -> list[Path]:
    result = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=ROOT,
        capture_output=True,
        check=True,
    )
    return [ROOT / item.decode("utf-8") for item in result.stdout.split(b"\0") if item]


def main() -> int:
    findings: list[str] = []
    skipped: list[str] = []
    for path in tracked_files():
        if path.suffix.lower() in SKIP_SUFFIXES or not path.is_file():
            continue
        if path.stat().st_size > MAX_BYTES:
            skipped.append(f"{path.relative_to(ROOT)} (too large)")
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            skipped.append(f"{path.relative_to(ROOT)} (non-UTF-8/unreadable)")
            continue
        for line_number, line in enumerate(text.splitlines(), 1):
            for name, pattern in PATTERNS:
                match = pattern.search(line)
                if match:
                    findings.append(
                        f"{path.relative_to(ROOT)}:{line_number}: {name} "
                        f"(redacted, length={len(match.group(0))})"
                    )
            assignment = PROJECT_SECRET.search(line)
            if assignment and not PLACEHOLDER.search(assignment.group(2)):
                findings.append(
                    f"{path.relative_to(ROOT)}:{line_number}: project_secret_assignment "
                    "(redacted)"
                )
            db_url = DB_URL.search(line)
            if db_url and not PLACEHOLDER.search(db_url.group(1)):
                findings.append(
                    f"{path.relative_to(ROOT)}:{line_number}: database_url_password "
                    "(redacted)"
                )
    if skipped:
        print("Secret scan skipped:")
        for item in skipped:
            print(f"  {item}")
    if findings:
        print("Potential secrets found:")
        for finding in findings:
            print(f"  {finding}")
        return 1
    print(
        f"Secret scan passed: {len(tracked_files())} tracked files, "
        "no high-confidence patterns"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
