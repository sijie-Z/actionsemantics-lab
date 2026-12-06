param(
    [switch]$Integration
)

$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

function Invoke-Checked {
    param(
        [string]$Label,
        [scriptblock]$Command
    )
    Write-Host "== $Label =="
    & $Command
    if ($LASTEXITCODE -ne 0) {
        throw "$Label failed with exit code $LASTEXITCODE"
    }
}

Invoke-Checked "ruff check" { uv run ruff check . }
Invoke-Checked "ruff format" { uv run ruff format --check . }
Invoke-Checked "mypy" { uv run mypy services tests packages }
Invoke-Checked "unit/protocol" { uv run pytest -m "unit or protocol" -q }
Invoke-Checked "web install" { pnpm install --frozen-lockfile }
Invoke-Checked "web lint" { pnpm lint }
Invoke-Checked "web build" { pnpm --filter @asl/web build }
Invoke-Checked "web unit" { pnpm --filter @asl/web test }
Invoke-Checked "web bff e2e" { pnpm --filter @asl/web test:e2e }
Invoke-Checked "supply chain" { uv run python scripts/supply_chain.py --check }
Invoke-Checked "secret scan" { uv run python scripts/secret_scan.py }
Invoke-Checked "spec validation" { uv run --with-requirements scripts/requirements-validation.txt python scripts/validate_specs.py --check-commits }
Invoke-Checked "manifest" { uv run --with-requirements scripts/requirements-validation.txt python scripts/validate_specs.py --check-manifest }

if ($Integration) {
    Invoke-Checked "compose config" { docker compose -f infra/compose.dev.yml config --quiet }
    Invoke-Checked "postgres compose" { docker compose -f infra/compose.dev.yml up -d postgres }
    $env:ASL_PG_HOST = "127.0.0.1"
    $env:ASL_PG_PORT = "55432"
    $env:MIGRATION_DATABASE_URL = "postgresql+psycopg://asl_bootstrap:local-only-change-me@127.0.0.1:55432/actionsemantics"
    $env:DATABASE_URL = "postgresql+psycopg://asl_control_login:local-control-only-change-me@127.0.0.1:55432/actionsemantics"
    $env:BUSINESS_DATABASE_URL = "postgresql+psycopg://asl_business_login:local-business-only-change-me@127.0.0.1:55432/actionsemantics"
    $env:PAYMENT_DATABASE_URL = "postgresql+psycopg://asl_payment_login:local-payment-only-change-me@127.0.0.1:55432/actionsemantics"
    $env:ORACLE_DATABASE_URL = "postgresql+psycopg://asl_oracle_login:local-oracle-only-change-me@127.0.0.1:55432/actionsemantics"
    $env:PAYMENT_IDEMPOTENCY_HMAC_SECRET = "local-only-replace-with-32-random-bytes"
    Invoke-Checked "integration" { uv run pytest -m integration -q }
}

Write-Host "CI checks completed."
