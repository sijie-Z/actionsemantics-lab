# ActionSemantics Lab

[English](README.md) | **简体中文**

[![CI](https://github.com/sijie-Z/actionsemantics-lab/actions/workflows/ci.yml/badge.svg)](https://github.com/sijie-Z/actionsemantics-lab/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)

ActionSemantics Lab 是一个 local-first 的开发者测试工作台，用来验证**有状态 MCP 工具**
在传输生命周期事件与业务提交边界上的端到端语义。

它只回答一个很窄的问题：

> 当一个 MCP 写请求被取消、断开、重试、延迟或重复投递时，MCP Server 及其下游业务系统
> 是否仍然只产生工具契约允许的效果？能否由独立 Oracle 证明？

它**不是** Agent 框架、通用 MCP Inspector、支付网关，也不承诺 exactly-once。它是一个
使用合成退款环境的预生产测试工作台。

**状态：** `v0.2.0` 已发布（2026-12-06）。  
**开发包版本：** 1.0.8（2026-12-03）。`main` 已包含 post-v0.1.0 的
批次 1–6（run 隔离、producer evidence、replay integrity、seed 上界）。
`v0.2.0` 已打 tag；剩余架构缺口记录在 issue #33。

![Real-stack run](_GATE_EVIDENCE/raw/ui-real-stack-postrc.png)

## 测试范围

| 生命周期 / 提交边界场景           | 期望证据                              |
| --------------------------------- | ------------------------------------- |
| 提交前取消                        | 无持久效果；观察到取消                |
| 客户端在服务端提交后超时          | 效果存在；响应丢失不是回滚            |
| 提交后响应丢失                    | 效果存在；客户端见失败，Oracle 见提交 |
| detached late commit + 读模型延迟 | 提交与可见性是分开的观测              |
| 重复投递 / 同 key 重试            | 契约下最多一个效果                    |
| changed payload 或新 key 重试     | 能检测契约违规                        |
| legacy 与 modern MCP profile      | 明确记录协议 revision                 |

Evaluator 只返回 `PASS`、`FAIL`、`UNKNOWN`。**UNKNOWN 永远不会被提升为 PASS/FAIL**，
也不宣称 exactly-once。

## 核心组件

- **MCP 协议工作台** — modern `2026-07-28` 与 legacy `2025-11-25` Streamable HTTP
  路径，request-scoped SSE 取消证据，严格 Header/Body 与 `Mcp-Param-*` 校验。
- **确定性故障调度器** — 基于 seed 和事件门控，覆盖 client、proxy、reference
  server、payment simulator、read model。
- **退款沙箱** — PostgreSQL 17、Alembic、control/business/payment/Oracle 分角色、
  合成数据、列级只读 Oracle。
- **Effect Contract 引擎** — JSON Schema + Pydantic 校验、不可变版本、
  RFC 8785 指纹、PASS/FAIL/UNKNOWN 判定。
- **追加式证据** — 六级 ID、baseline/final Oracle snapshot、三泳道
  Agent/MCP/Backend timeline、JSON/HTML/JUnit/Pytest 导出。
- **FastAPI Control API + Next.js BFF/UI** — bearer API、同源 BFF、
  session/CSRF、allowlist proxy、run workspace 与报告。
- **Reliability Matrix** — 按 protocol profile、agent adapter、contract 和
  fault signature 对比确定性 run。
- **Fault-plan dry-run** — 校验 fault plan 并预览哪些事件门控故障会触发，
  不执行 target、不创建 run。
- **Duplicate/concurrent attempts** — 同一 logical action 下记录多个关联
  attempt/request；same-key 重试保持一个效果，new-key 重试暴露重复效果；
  `concurrent_*` fault 使用 wall-clock 并行 MCP 调用；模拟
  crash-after-backend-success 时 Oracle effect=1 但本地结果保持 UNKNOWN。
- **Target discovery probe** — 持久化 MCP server name/version、协商 protocol、
  capabilities、last-seen 和脱敏 probe 错误。
- **Static replay demo** — [`/demo`](apps/web/app/demo/page.tsx) 渲染内置
  synthetic FAIL run，无需 API key，也不执行 target。
- **Pluggable Oracle adapter** — 默认 PostgreSQL reader，可选本地 HTTP Oracle，
  支持 run/order scope 和 UNKNOWN 安全失败。
- **Optional real LLM adapter** — Anthropic 工具调用、服务端 key、有限预算/超时、
  记录 model/version/usage，并在任何 MCP 调用前做 scope 校验；仅 mock 测试，
  不作为 required CI lane。

## 快速开始（Docker Compose）

```bash
git clone https://github.com/sijie-Z/actionsemantics-lab.git
cd actionsemantics-lab
cp .env.example .env
docker compose --env-file .env -f infra/compose.dev.yml up -d --build --wait
```

打开 <http://127.0.0.1:3000/login>，输入 `.env` 中的
`ASL_UI_BOOTSTRAP_TOKEN`，然后注册 Compose MCP target：

- endpoint：`http://mcp:58001/mcp`
- environment：`docker_compose`

创建 contract 和 scenario，启动 scripted run。成功 run 会显示
Agent/MCP/Backend timeline 和独立 Oracle 判定。

### 隔离配置

Compose 默认已启用单实例上的 per-run 数据库克隆（`ASL_RUN_DB_PROFILE=database`）。
所有 PostgreSQL 进程都是本地单节点实例：不提供托管 HA、故障切换、复制或备份/恢复配置。
如需把 provider ledger 和 read model 放到独立 PostgreSQL 实例：

```bash
docker compose --env-file .env -f infra/compose.dev.yml -f infra/compose.provider-isolated.yml up -d --build --wait
```

run 数据库默认保留；清理必须显式执行，且默认 dry-run：

```bash
# 需要部署环境中的 DATABASE_URL 与 run-admin URL
uv run python scripts/run_db_retention.py --days 14          # dry run
uv run python scripts/run_db_retention.py --days 14 --apply  # 删除符合条件的历史 run 数据库
```

只有超过 cutoff 的终态 run、且数据库名严格匹配 `asl_run_<32hex>` 才会被删除；
control 中的事件、快照和报告不会被该命令删除。

`.env.example` 的默认值仅用于本地。超出 loopback 暴露前必须更换 token 和 secret。

## 本地开发

```bash
uv sync
pnpm install
uv run pytest -m "unit or protocol" -q
uv run pytest -m integration -q     # 需要本地 PostgreSQL 17
pnpm --filter @asl/web test
pnpm lint
```

完整本地 CI：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/ci.ps1 -Integration
```

## CI 与安全

GitHub Actions 在 `develop` 和 `main` 上运行 **9 个 required checks**：

`lint`、`typecheck`、`test`、`integration`、`contract`、`compose`、`node`、
`supply-chain`、`real-stack`

其中 `real-stack` 会构建完整 Compose 栈，并用 headless Chromium 跑到真实
PASS 报告。CodeQL 默认 setup 覆盖 `actions`、`python`、`javascript-typescript`；
secret scanning、push protection、Dependabot 均已启用。

安全不变量：

- 不连接生产支付系统；
- 不向 Agent/Proxy/browser 暴露 Oracle 凭证；
- 不宣称 exactly-once；
- 不把 UNKNOWN 转成 PASS/FAIL；
- 金额使用整数 minor units；
- 证据 append-only；
- 默认只监听 localhost。

## 仓库结构

| 路径              | 内容                                                             |
| ----------------- | ---------------------------------------------------------------- |
| `services/`       | MCP server、proxy、API、worker、Oracle、fault scheduler、sandbox |
| `packages/`       | Python 包（contracts、evaluation、IDs）                          |
| `apps/web/`       | Next.js UI 与同源 BFF                                            |
| `database/`       | schema、roles、grants、Alembic migrations                        |
| `tests/`          | unit、protocol、integration、security 测试                       |
| `infra/`          | Docker Compose 与容器定义                                        |
| `scripts/`        | CI、校验、SBOM、secret scan、gate evidence                       |
| `docs/`           | PRD、架构、API 契约、运维、交付文档                              |
| `_GATE_EVIDENCE/` | gate 与 release 证据                                             |

## 文档

- [PRD](docs/01_product/PRD.md)
- [Gate map](docs/05_plan/GATE_MAP.md)
- [架构](docs/03_architecture/system_architecture.md)
- [本地认证](docs/08_operations/local_authentication.md)
- [实现状态](docs/IMPLEMENTATION_STATUS.md)
- [发布清单](docs/09_delivery/RELEASE_CHECKLIST.md)
- [供应链](docs/09_delivery/SUPPLY_CHAIN.md)
- [v0.2.0 release notes](docs/09_delivery/RELEASE_NOTES_v0.2.0.md)
- [v0.1.0 release notes](docs/09_delivery/RELEASE_NOTES_v0.1.0.md)
- [Post-RC iteration 证据](_GATE_EVIDENCE/post_rc_iteration.md)
- [Changelog](CHANGELOG.md)

## License

Apache License 2.0。见 [LICENSE](LICENSE) 与 [NOTICE](NOTICE)。

## 已知限制

- 本地单用户工作台，没有多租户 identity/RLS。
- 所有 PostgreSQL 进程都是本地单节点实例；不提供托管 HA、故障切换、复制或备份/恢复配置。
- 主机本地开发仍可能使用直连 DB Oracle adapter；Docker Compose 已由独立 `oracle_service` 隔离 Oracle 凭证。
- CSP 目前使用 inline Next bootstrap；nonce/hash CSP 延后。
- LIMBO 没有公开 harness；IdempotencyBench 真实模型 pilot 尚未运行。
- `v0.2.0` 已打 tag；剩余架构缺口记录在 issue #33。

---

**语言：** [English](README.md) | [简体中文](README.zh-CN.md)
