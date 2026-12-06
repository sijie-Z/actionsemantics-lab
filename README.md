# ActionSemantics Lab

**English** | [简体中文](README.zh-CN.md)

[![CI](https://github.com/sijie-Z/actionsemantics-lab/actions/workflows/ci.yml/badge.svg)](https://github.com/sijie-Z/actionsemantics-lab/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)

ActionSemantics Lab is a local-first developer workbench for testing the
end-to-end semantics of **state-changing MCP tools** across transport lifecycle
events and business commit boundaries.

It asks a narrow question:

> When an MCP write is cancelled, disconnected, retried, delayed, or delivered
> more than once, does the MCP server and its downstream business system produce
> exactly the effects allowed by the tool's declared contract — and can an
> independent Oracle demonstrate it?

It is **not** an agent framework, a generic MCP inspector, a payment gateway, or
a claim of exactly-once execution. It is a pre-production test workbench using a
synthetic refund environment.

**Status:** `v0.2.0` released (2026-12-06).  
**Development pack:** 1.0.8 (2026-12-03). `main` contains the post-v0.1.0
batches 1–6 (run isolation, producer evidence, replay integrity, seed bounds).
`v0.2.0` is tagged; remaining architectural gaps are tracked in issue #33.

![Real-stack run](_GATE_EVIDENCE/raw/ui-real-stack-postrc.png)

## What it tests

| Lifecycle / commit-boundary case | Expected evidence |
|---|---|
| Request cancelled before commit | no durable effect, cancellation observed |
| Client times out after server commit | effect exists; response loss is not rollback |
| Response dropped after commit | effect exists; client sees failure, Oracle sees commit |
| Detached late commit + read-model lag | commit and visibility are separate observations |
| Duplicate delivery / retry with same key | at most one effect under the contract |
| Retry with changed payload or new key | contract violation is detected |
| Legacy and modern MCP profiles | protocol revision is recorded explicitly |

The evaluator returns `PASS`, `FAIL`, or `UNKNOWN`. **UNKNOWN is never promoted
to PASS/FAIL**, and no exactly-once guarantee is made.

## Core components

- **MCP protocol workbench** — modern `2026-07-28` and legacy `2025-11-25`
  Streamable HTTP paths, request-scoped SSE cancellation evidence, strict
  Header/Body and `Mcp-Param-*` validation.
- **Deterministic fault scheduler** — seeded, event-gated faults across client,
  proxy, reference server, payment simulator and read model.
- **Refund sandbox** — PostgreSQL 17, Alembic, separate control/business/payment/
  Oracle roles, synthetic data, column-scoped read-only Oracle.
- **Effect Contract engine** — JSON Schema + Pydantic validation, immutable
  versions, RFC 8785 fingerprints, PASS/FAIL/UNKNOWN evaluation.
- **Append-only evidence** — six-level IDs, baseline/final Oracle snapshots,
  three-lane Agent/MCP/Backend timeline, JSON/HTML/JUnit/Pytest exports.
- **FastAPI Control API + Next.js BFF/UI** — bearer API, same-origin BFF,
  session/CSRF, allowlisted proxy, run workspace and reports.
- **Reliability Matrix** — compare protocol profile, agent adapter, contract and
  fault signature across deterministic runs.
- **Fault-plan dry-run** — validate a plan and preview which event-gated faults
  would fire without executing a target or creating a run.
- **Duplicate/concurrent attempts** — one logical action, linked attempt/request
  IDs; same-key retry stays at one effect, new-key retry exposes a duplicate;
  `concurrent_*` faults use wall-clock parallel MCP calls; a simulated
  crash-after-backend-success leaves Oracle effect=1 but local UNKNOWN.
- **Target discovery probe** — persist MCP server name/version, negotiated
  protocol, capabilities, last-seen and redacted probe errors.
- **Static replay demo** — [`/demo`](apps/web/app/demo/page.tsx) renders a
  bundled synthetic FAIL run with no API key or target execution.
- **Pluggable Oracle adapter** — PostgreSQL reader by default, optional local HTTP
  Oracle, with run/order scope fencing and UNKNOWN-safe failures.
- **Optional real LLM adapter** — Anthropic tool calling with a server-side key,
  finite budget/timeout, model/version/usage recording and scope validation
  before any MCP call; mocked tests only, not a required CI lane.

## Quick start (Docker Compose)

```bash
git clone https://github.com/sijie-Z/actionsemantics-lab.git
cd actionsemantics-lab
cp .env.example .env
docker compose --env-file .env -f infra/compose.dev.yml up -d --build --wait
```

Open <http://127.0.0.1:3000/login>, enter the local
`ASL_UI_BOOTSTRAP_TOKEN` from `.env`, then register the Compose MCP target:

- endpoint: `http://mcp:58001/mcp`
- environment: `docker_compose`

Create a contract and scenario, then start a scripted run. A passing run shows
the Agent/MCP/Backend timeline and an independent Oracle verdict.


### Isolation profiles

Compose already enables per-run database clones (`ASL_RUN_DB_PROFILE=database`)
on one PostgreSQL instance. Every PostgreSQL process remains a local single-node
instance: there is no managed HA, failover, replication or backup/restore profile.
To place the provider ledger and read model on a
separate PostgreSQL instance:

```bash
docker compose --env-file .env -f infra/compose.dev.yml -f infra/compose.provider-isolated.yml up -d --build --wait
```

Run databases are retained by default. Cleanup is explicit and dry-run-first:

```bash
# Provide DATABASE_URL and the run-admin URLs from the deployment environment.
uv run python scripts/run_db_retention.py --days 14          # dry run
uv run python scripts/run_db_retention.py --days 14 --apply  # drop eligible terminal runs
```

Only terminal runs older than the cutoff with exact `asl_run_<32hex>` database
names are eligible; control evidence is never deleted by this command.

The default `.env.example` values are local-only. Change tokens and secrets
before exposing anything beyond loopback.

## Local development

```bash
uv sync
pnpm install
uv run pytest -m "unit or protocol" -q
uv run pytest -m integration -q     # needs local PostgreSQL 17
pnpm --filter @asl/web test
pnpm lint
```

Full local CI:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/ci.ps1 -Integration
```

## CI and security

GitHub Actions runs **nine required checks** on `develop` and `main`:

`lint`, `typecheck`, `test`, `integration`, `contract`, `compose`, `node`,
`supply-chain`, `real-stack`

`real-stack` builds the full Compose stack and drives a headless Chromium run to
a real PASS report. CodeQL default setup covers `actions`, `python` and
`javascript-typescript`; secret scanning, push protection and Dependabot are
enabled.

Security invariants:

- never connect to production payment systems;
- never expose Oracle credentials to the Agent/Proxy/browser;
- never claim exactly-once;
- never convert UNKNOWN into PASS/FAIL;
- money is integer minor units;
- evidence is append-only;
- localhost-only defaults.

## Repository map

| Path | Contents |
|---|---|
| `services/` | MCP server, proxy, API, worker, Oracle, fault scheduler, sandbox |
| `packages/` | Python packages (contracts, evaluation, IDs) |
| `apps/web/` | Next.js UI and same-origin BFF |
| `database/` | schema, roles, grants, Alembic migrations |
| `tests/` | unit, protocol, integration and security tests |
| `infra/` | Docker Compose and container definitions |
| `scripts/` | CI, validation, SBOM, secret scan, gate evidence |
| `docs/` | PRD, architecture, API contracts, operations, delivery |
| `_GATE_EVIDENCE/` | gate and release evidence |

## Documentation

- [PRD](docs/01_product/PRD.md)
- [Gate map](docs/05_plan/GATE_MAP.md)
- [Architecture](docs/03_architecture/system_architecture.md)
- [Local authentication](docs/08_operations/local_authentication.md)
- [Implementation status](docs/IMPLEMENTATION_STATUS.md)
- [Release checklist](docs/09_delivery/RELEASE_CHECKLIST.md)
- [Supply chain](docs/09_delivery/SUPPLY_CHAIN.md)
- [v0.2.0 release notes](docs/09_delivery/RELEASE_NOTES_v0.2.0.md)
- [v0.1.0 release notes](docs/09_delivery/RELEASE_NOTES_v0.1.0.md)
- [Post-RC iteration evidence](_GATE_EVIDENCE/post_rc_iteration.md)
- [Changelog](CHANGELOG.md)

## License

Apache License 2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).

## Known limitations

- Local single-user workbench; no multi-tenant identity/RLS.
- All PostgreSQL processes are local single-node instances; no managed HA, failover, replication or backup/restore profile is provided.
- Host-run development may still use the direct DB Oracle adapter; Docker Compose isolates it in a standalone `oracle_service`.
- CSP uses inline Next bootstrap; nonce/hash CSP is deferred.
- LIMBO has no public harness; IdempotencyBench real-model pilot has not run.
- v0.2.0 is tagged; remaining architectural gaps are tracked in GitHub issue #33.

---

**Language:** [English](README.md) | [简体中文](README.zh-CN.md)
