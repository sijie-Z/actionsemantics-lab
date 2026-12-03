# 本地开发与运行手册

## 1. 开发环境建议

- Python 3.12（MCP SDK v2 安装后在 Gate 0 核实支持范围）。
- Node.js 22 LTS（前端实际版本在创建 lockfile 时固定）。
- `uv` 管理 Python 环境和 lockfile。
- `pnpm` 管理前端依赖。
- Docker Engine + Docker Compose。
- PostgreSQL 17（Compose image；锁定 patch digest/版本标签）。
- Git。

不要在文档里写 `latest` 作为生产依赖版本。开发时可先使用明确的主次版本标签，release 前再 pin digest。

## 2. 预计仓库结构

```text
actionsemantics-lab/
├── apps/
│   └── web/                      # Next.js
├── services/
│   ├── api/                      # FastAPI control API
│   ├── worker/                   # Single experiment worker
│   ├── proxy/                    # MCP Streamable HTTP proxy
│   ├── mcp_refund_server/        # Reference MCP server
│   └── payment_simulator/        # Test-only business service
├── packages/
│   ├── contracts/                # Pydantic + JSON Schema
│   ├── event_model/              # Domain event model
│   └── agent_adapters/           # Scripted + LLM adapter interfaces
├── database/
│   ├── migrations/              # Alembic revisions; one schema source of truth
│   ├── schema.sql               # reviewed reference snapshot; not a second schema writer
│   ├── roles.sql                # LOGIN roles + least-privilege grants
│   └── seed/
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── protocol/
│   ├── e2e/
│   └── security/
├── infra/
│   └── compose.dev.yml
├── docs/
└── scripts/
```

## 3. Bootstrap sequence (to be implemented)

1. Copy `.env.example` to `.env` and fill only local development values. Compose reads the `.env` next to the compose file by default; either pass `--env-file .env` explicitly or place `.env` in `infra/`.
2. `docker compose --env-file .env -f infra/compose.dev.yml up -d postgres`.
3. Run `alembic upgrade head` using `MIGRATION_DATABASE_URL` (the disposable local migration/bootstrap owner). Then run `database/roles.sql` as that same database owner to create application LOGIN roles and grant privileges; **re-run it after every migration that adds a table or changes access**. Seed synthetic refund data. `database/schema.sql` is a reviewed reference snapshot to reconcile into the first Alembic revision; Compose no longer executes it automatically, and once Alembic exists do not run the snapshot as a second schema writer. These placeholder passwords are for disposable local development only; replace them with secret-managed values outside local Compose. Never use the migration/bootstrap owner from application services.
4. Generate four distinct secrets (`ASL_CONTROL_API_TOKEN`, `ASL_UI_BOOTSTRAP_TOKEN`, `ASL_SESSION_SECRET`, `PAYMENT_IDEMPOTENCY_HMAC_SECRET`), configure exact `ASL_ALLOWED_ORIGINS` and `ASL_ALLOWED_HOSTS`; see `local_authentication.md`.
5. Start API and Worker.
6. Start Payment Simulator and Reference MCP Server.
7. Start Proxy.
8. Start Next.js Web UI on `127.0.0.1:3000`. The browser must use same-origin Next.js BFF routes; FastAPI Bearer tokens remain server-side. FastAPI `/docs`, `/redoc` and `/openapi.json` must be disabled or Bearer-protected.
9. Run `uv run pytest -m reference_e2e` and `pnpm test:e2e`.

The compose file in this pack is an infrastructure bootstrap example that currently starts PostgreSQL only, not the final full product topology. The `.env.example` is a host-run development profile (`127.0.0.1` endpoints). When the coding agent adds API/Worker/Proxy/MCP/Payment containers to Compose, it must provide a separate internal Compose environment profile using service DNS names (for example `http://mcp-refund-server:8001/mcp`, `http://payment-sim:8002`) and must not reuse host-loopback addresses from inside containers.

## 4. Environment variables (proposed)

| Variable | Description | Required | Sensitive |
|---|---|---:|---:|
| `APP_ENV` | local/test/demo | Yes | No |
| `POSTGRES_PASSWORD` | Bootstrap Postgres password consumed by Compose; changing it requires updating `MIGRATION_DATABASE_URL` | Yes for local Compose | Yes |
| `MIGRATION_DATABASE_URL` | Alembic migration owner; migration jobs only | Yes for migrations | Yes |
| `DATABASE_URL` | Control DB connection (runtime role) | Yes | Yes |
| `BUSINESS_DATABASE_URL` | MCP Server 本地业务状态 DB | Yes | Yes |
| `PAYMENT_DATABASE_URL` | Payment Simulator / provider-effect writer | Yes | Yes |
| `ORACLE_DATABASE_URL` | Oracle read-only DB connection | Yes | Yes |
| `MCP_TARGET_ALLOWLIST` | Exact allowed target origins (`scheme://host:port`); server additionally resolves and pins approved IPs | Yes | No |
| `PAYMENT_IDEMPOTENCY_HMAC_SECRET` | Payment Simulator only; minimum 32 random bytes, local disposable value in `.env.example` | Yes | Yes |
| `ASL_ALLOWED_ORIGINS` | Exact browser origins permitted to call state-changing local BFF routes | Yes | No |
| `ASL_ALLOWED_HOSTS` | Exact Host allowlist (comma-separated) for DNS-rebinding defense | Yes | No |
| `ASL_CONTROL_API_TOKEN` | FastAPI server-to-server Bearer token; server-side only | Yes | Yes |
| `ASL_UI_BOOTSTRAP_TOKEN` | One-user local UI login bootstrap secret | Yes | Yes |
| `ASL_SESSION_SECRET` | Signs local UI session cookies; distinct from other tokens | Yes | Yes |
| `CONTROL_API_BASE_URL` | Next.js BFF server-side URL for FastAPI; never browser-configured | Yes | No |
| `MCP_SERVER_BASE_URL` | Reference MCP endpoint; host-run profile uses `127.0.0.1:58001`, Compose profile uses service DNS | Yes | No |
| `PAYMENT_SIM_BASE_URL` | Reference Payment Simulator; host-run profile uses `127.0.0.1:58002`, Compose profile uses service DNS | Yes | No |
| `MODEL_PROVIDER` | Optional real LLM provider | No | No |
| `MODEL_API_KEY` | User-managed provider key | No | Yes |
| `MODEL_NAME` | Model identifier | No | No |
| `MODEL_COST_LIMIT_USD` | Server-side default hard cost cap for paid LLM Runs (example: `1.00` USD); every LLM Run resolves and snapshots a finite positive effective cap | No (safe built-in fallback required) | No |
| `ASL_TEST_MODE` | Enables reference server fault hooks; default `false`, enable only for the controlled fixture | Yes for local tests | No |
| `ASL_PUBLIC_DEMO` | Read-only demo mode | No | No |

No secrets belong in scenario YAML, frontend local storage, event payloads or exported reports. Generate fresh, distinct `PAYMENT_IDEMPOTENCY_HMAC_SECRET`, `ASL_CONTROL_API_TOKEN`, `ASL_UI_BOOTSTRAP_TOKEN`, and `ASL_SESSION_SECRET` values. The Control API bearer token must remain server-side; the browser talks only to the same-origin Next.js BFF. The BFF must enforce exact `Origin`, `ASL_ALLOWED_HOSTS`, `Sec-Fetch-Site`, session and CSRF checks. `MCP_TARGET_ALLOWLIST` contains only MCP targets; the Payment Simulator is not a target. Never load the entire `.env` into the Agent or Proxy process; inject only the variables each service needs.

## 5. Safe local test workflow

- Use only synthetic `refund_case_id`, `order_id` and `provider_payment_id` values.
- Reset DB state before each run.
- Verify Target URL resolves only to an approved local host.
- Enable `ASL_TEST_MODE` only for the controlled reference fixture; default is `false`.
- Run deterministic scenarios before any LLM request.
- When using real LLM, set a cost cap and max wall-clock duration.
- Inspect redaction before sharing reports.

## 6. Release checklist

- All declared profile-scoped lifecycle behavior tests pass; do not describe this as complete MCP protocol certification.
- All required acceptance gates pass.
- `pip-audit` / `uv audit` or equivalent dependency security check recorded.
- `pnpm audit` findings triaged.
- SPDX SBOM generated for release.
- License/NOTICE for all reused code included.
- Secret scanning passed.
- Docker images pinned and run as non-root where feasible.
- Static Demo uses synthetic frozen Runs only.
- README clearly states no Exactly-Once guarantee and no production testing by default.
