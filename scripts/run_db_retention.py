"""Drop isolated run databases older than a terminal-run cutoff.

Usage:
  python scripts/run_db_retention.py --days 14            # dry run
  python scripts/run_db_retention.py --days 14 --apply    # actually drop
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.runtime.run_db_retention import run_retention


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, required=True, help="terminal run age cutoff")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="drop candidates; without this flag the command is a dry run",
    )
    args = parser.parse_args(argv)
    if args.days < 1:
        parser.error("--days must be at least 1")
    control_url = os.environ.get("DATABASE_URL")
    if not control_url:
        print("DATABASE_URL is required", file=sys.stderr)
        return 2
    result = run_retention(
        control_url,
        older_than_days=args.days,
        dry_run=not args.apply,
    )
    print(json.dumps(result, indent=2, default=str))
    return 1 if result["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
