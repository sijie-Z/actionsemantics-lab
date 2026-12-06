#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

echo "== ruff =="
uv run ruff check .
uv run ruff format --check .

echo "== mypy =="
uv run mypy services tests packages

echo "== unit/protocol =="
uv run pytest -m "unit or protocol" -q

echo "== web =="
pnpm install --frozen-lockfile
pnpm lint
pnpm --filter @asl/web build
pnpm --filter @asl/web test
pnpm --filter @asl/web test:e2e

uv run python scripts/supply_chain.py --check
uv run python scripts/secret_scan.py

echo "== spec + manifest =="
uv run --with-requirements scripts/requirements-validation.txt python scripts/validate_specs.py --check-commits
uv run --with-requirements scripts/requirements-validation.txt python scripts/validate_specs.py --check-manifest

if [[ "${1:-}" == "--integration" ]]; then
  echo "== integration =="
  docker compose -f infra/compose.dev.yml config --quiet
  docker compose -f infra/compose.dev.yml up -d postgres
  export ASL_PG_HOST=127.0.0.1
  export ASL_PG_PORT=55432
  export MIGRATION_DATABASE_URL="postgresql+psycopg://asl_bootstrap:local-only-change-me@127.0.0.1:55432/actionsemantics"
  export DATABASE_URL="postgresql+psycopg://asl_control_login:local-control-only-change-me@127.0.0.1:55432/actionsemantics"
  export BUSINESS_DATABASE_URL="postgresql+psycopg://asl_business_login:local-business-only-change-me@127.0.0.1:55432/actionsemantics"
  export PAYMENT_DATABASE_URL="postgresql+psycopg://asl_payment_login:local-payment-only-change-me@127.0.0.1:55432/actionsemantics"
  export ORACLE_DATABASE_URL="postgresql+psycopg://asl_oracle_login:local-oracle-only-change-me@127.0.0.1:55432/actionsemantics"
  export PAYMENT_IDEMPOTENCY_HMAC_SECRET="local-only-replace-with-32-random-bytes"
  uv run pytest -m integration -q
fi

echo "CI checks completed."
