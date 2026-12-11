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

## 3. Bootstrap sequence (implemented)

1. Copy `.env.example` to `.env` and replace the disposable secrets:
   `ASL_CONTROL_API_TOKEN`, `ASL_UI_BOOTSTRAP_TOKEN`, `ASL_SESSION_SECRET`,
   `PAYMENT_IDEMPOTENCY_HMAC_SECRET`, `ASL_PAYMENT_API_TOKEN`,
   `ASL_PAYMENT_MCP_TOKEN` and, when producer evidence is enabled,
   `ASL_PAYMENT_EVIDENCE_TOKEN`. Do not reuse any value. Compose supplies local
   defaults for the payment tokens; a host-run profile must set them explicitly,
   otherwise every Payment Simulator `/internal/*` call fails closed with 503
   `PAYMENT_AUTH_NOT_CONFIGURED`. The legacy `ASL_PAYMENT_INTERNAL_TOKEN` is
   disabled unless `ASL_ALLOW_LEGACY_PAYMENT_BEARER=true`.
2. Start the full local stack:

   ```bash
   docker compose --env-file .env -f infra/compose.dev.yml up -d --build --wait
   ```

   The `migrate` service runs `alembic upgrade head`, then `database/roles.sql` and the
   deterministic Gate 1 seed. Application containers run as non-root (`app`, uid 10001; web
   `node`, uid 1000), have no Docker socket and only web/Postgres publish
   loopback ports.
3. Open `http://127.0.0.1:3000/login` and enter `ASL_UI_BOOTSTRAP_TOKEN`.
4. Register the Compose MCP target in the UI with:
   - endpoint `http://mcp:58001/mcp`
   - environment `Docker Compose (private network)`
   - protocol `mcp-http-2026-07-28`
   The API resolves `mcp` to a private address and revalidates it at run start.
5. The FastAPI Control API is intentionally **not published** to the host; the
   browser uses the same-origin Next.js BFF. `/docs`, `/redoc` and
   `/openapi.json` are disabled.

For host-run development, use the host-loopback profile from `.env.example` and
`scripts/ci.ps1 -Integration`; do not mix host-loopback URLs into containers.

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
| `ASL_ALLOWED_TARGET_HOSTS` | Exact allowed target hostnames (no scheme or port; any port on the host, except the Payment Simulator origin); server resolves every address against the profile policy and pins approved IPs | Yes | No |
| `PAYMENT_IDEMPOTENCY_HMAC_SECRET` | Payment Simulator only; minimum 32 random bytes, local disposable value in `.env.example` | Yes | Yes |
| `ASL_ALLOWED_ORIGINS` | Exact browser origins permitted to call state-changing local BFF routes | Yes | No |
| `ASL_ALLOWED_HOSTS` | Exact Host allowlist (comma-separated) for DNS-rebinding defense | Yes | No |
| `ASL_CONTROL_API_TOKEN` | FastAPI server-to-server Bearer token; server-side only | Yes | Yes |
| `ASL_UI_BOOTSTRAP_TOKEN` | One-user local UI login bootstrap secret | Yes | Yes |
| `ASL_SESSION_SECRET` | Signs local UI session cookies; distinct from other tokens | Yes | Yes |
| `CONTROL_API_BASE_URL` | Next.js BFF server-side URL for FastAPI; never browser-configured | Yes | No |
| `MCP_SERVER_BASE_URL` | Reference MCP endpoint; host-run profile uses `127.0.0.1:58001`, Compose profile uses service DNS | Yes | No |
| `PAYMENT_SIM_BASE_URL` | Reference Payment Simulator; host-run profile uses `127.0.0.1:58002`, Compose profile uses service DNS | Yes | No |
| `ASL_PAYMENT_API_TOKEN` | Control API bearer for every Payment Simulator `/internal/*` route; the only caller allowed to register evidence channels | Yes | Yes |
| `ASL_PAYMENT_MCP_TOKEN` | MCP server bearer for Payment Simulator `/internal/*` routes; may create/cancel/query but not register evidence channels | Yes | Yes |
| `ASL_PAYMENT_INTERNAL_TOKEN` | Legacy shared bearer; ignored unless `ASL_ALLOW_LEGACY_PAYMENT_BEARER=true`, and even then it cannot register evidence channels | No | Yes |
| `ASL_ALLOW_LEGACY_PAYMENT_BEARER` | Explicit opt-in for the legacy shared bearer; default `false`; local compatibility only | No | No |
| `ASL_PAYMENT_EVIDENCE_TOKEN` | Second factor (`x-asl-internal-token`) for evidence-channel registration; required when component evidence is enabled | When `ASL_COMPONENT_EVIDENCE=true` | Yes |
| `ASL_COMPONENT_EVIDENCE` | Enables producer-originated component evidence; Compose uses `true`. `env_flag` also accepts `1`/`yes`/`on` | No | No |
| `MODEL_PROVIDER` | Optional real LLM provider | No | No |
| `MODEL_API_KEY` | User-managed provider key | No | Yes |
| `MODEL_NAME` | Model identifier | No | No |
| `MODEL_COST_LIMIT_USD` | Server-side default hard cost cap for paid LLM Runs (example: `1.00` USD); every LLM Run resolves and snapshots a finite positive effective cap | No (safe built-in fallback required) | No |
| `ASL_TEST_MODE` | Enables reference server fault hooks; default `false`, enable only for the controlled fixture | Yes for local tests | No |
| `ASL_PUBLIC_DEMO` | Read-only demo mode | No | No |

No secrets belong in scenario YAML, frontend local storage, event payloads or exported reports. Generate fresh, distinct `PAYMENT_IDEMPOTENCY_HMAC_SECRET`, `ASL_CONTROL_API_TOKEN`, `ASL_UI_BOOTSTRAP_TOKEN`, `ASL_SESSION_SECRET`, `ASL_PAYMENT_API_TOKEN`, `ASL_PAYMENT_MCP_TOKEN` and `ASL_PAYMENT_EVIDENCE_TOKEN` values. The legacy `ASL_PAYMENT_INTERNAL_TOKEN` should stay blank except in an explicitly enabled local compatibility window. The Control API bearer token must remain server-side; the browser talks only to the same-origin Next.js BFF. The BFF must enforce exact `Origin`, `ASL_ALLOWED_HOSTS`, `Sec-Fetch-Site`, session and CSRF checks. `ASL_ALLOWED_TARGET_HOSTS` contains only MCP targets; the Payment Simulator is not a target. Never load the entire `.env` into the Agent or Proxy process; inject only the variables each service needs.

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
