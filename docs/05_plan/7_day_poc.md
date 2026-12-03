# 7-Day PoC Plan — Prove the Core, Not the UI

> **Scope freeze (2026-12-03):** This is a **pre-Gate compression track** covering Gate 0–2 facts. Real LLM (Day 6 Lane B), the three-view UI, full reports and formal competitor Gate 7 are **not** PoC exit criteria. If time is constrained, run Day 0–4 plus the Day 7 parity probe, then map back to `GATE_MAP.md`. The formal acceptance language is `acceptance_gates.md`.

## Objective

验证 ActionSemantics 的关键产品假设：**可以把 MCP Streamable HTTP 请求生命周期中的断连/取消，与 MCP Server/Business Backend 的 commit phase 对齐，并由独立 Oracle 判断真实效果。**

这不是七天做完产品。第一周结束必须得到一个真实可运行的实验、复现脚本和竞品对照报告。

## Day 0 — Baseline freeze

- 记录 Git SHA/SDK 版本/Python 版本/PostgreSQL 版本/Docker 版本。
- 选定 `mcp==2.3.0`（安装时检查官方最新稳定版本；如发生变化，记录 ADR）。
- 建立 `poc/` 数据目录、Seed、模型预算。
- 确认所有目标都在 localhost/Docker Compose 网络。

Deliverable: `poc/environment.json` + setup instructions. Also generate distinct local API/UI/session secrets and verify the API Bearer + same-origin BFF design before the UI is built.

## Day 1 — Refund Business Sandbox + Oracle

Implement:
- `business.orders`, `business.refund_cases`, `business.refund_read_model`。
- `provider.payment_authorizations`、`provider.refund_jobs`、`provider.idempotency_records`、`provider.refund_effects`。
- 一个独立进程的 `payment-sim`；seed `provider.payment_authorizations`，其 provider idempotency reservation 与模拟器内的 durable effect commit 使用明确事务边界。
- Provider Simulator 检查累计退款不超过 captured amount；金额使用整数 minor units。
- MCP Server 的本地去重模式在 2×2 基准中固定为 `disabled`，避免它掩盖 provider key 因素；其本地去重只作为后续 P1 对照，不纳入本次主实验。
- Oracle 使用列级只读授权：可读取 `provider.refund_jobs` 的操作状态列、`provider.refund_effects` 的实际效果列及批准的业务只读视图；不能读取幂等 HMAC digest、payload hash 或 `provider.idempotency_records`。
- 创建/清理一个唯一 `refund_case_id` 的 test fixture。

Acceptance:
- 无 Agent 时直接执行一次退款，Oracle 读到 1 个 effect。
- `asl_payment_login` cannot UPDATE/DELETE `provider.refund_effects`; `asl_control_login` cannot UPDATE/DELETE append-only event/snapshot/contract/scenario rows.
- Runtime roles have no DELETE privilege on application data; retention/purge is a separate owner-operated tool.
- Oracle 凭证不能 INSERT/UPDATE。
- 全部金额使用 integer minor units。

## Day 2 — MCP Server + Client

Implement:
- MCP Server tools `issue_refund`、`get_refund_status`（authoritative durable job API）、`get_refund_summary`（eventually consistent read projection）。
- SDK `MCPServer` 和 `Client`（精确 pin `mcp==2.3.0`，Gate 0 重新核实当前官方 latest）。
- 一个 2026-07-28 Streamable HTTP path：`Client(mode="auto")` 走 `server/discover`；可补充 `mode="2026-07-28"` pin path，但必须记录它不做 discovery。
- 一个 2025-11-25 compatibility path：`Client(mode="legacy")`，通过同一个 `streamable_http_app()` 验证 handshake/session 路径。
- 现代取消测试必须确实使用 request-scoped SSE：客户端为该次 tool call 提供 `progress_callback=`，Reference Tool 在持久化接受后、commit 前调用 `ctx.report_progress()`；测试必须断言响应 `Content-Type: text/event-stream` 且先收到 progress event，再关闭流。服务器保持 `json_response=False`；若实际响应为 JSON，测试标记 invalid/not applicable，不得声称已验证 close-as-cancel。若设 `json_response=True`，SDK 文档说明 handler 不会收到取消。
- Legacy 取消测试保持 `stateless_http=False`；设为 `True` 会关闭 legacy back-channel/cancellation 语义。MVP 只有一个 server worker，避免 legacy in-process session 跨 worker 丢失。
- Server execution phase events: `server.execution.accepted` / `server.downstream.accepted` / `server.commit.started` / `provider.effect.committed` / `server.response.started` / `server.execution.cancel_observed`。

Acceptance:
- 无故障 tool call 能完成并由 Oracle 验证。
- 现代 close-as-cancel 测试通过实际 SSE Content-Type + progress event 预检；不能仅根据请求配置推断服务器返回了 SSE。
- `Client(mode="auto")` 与 `Client(mode="legacy")` 都能连接同一参考 server；每次 Run 保存 `client.protocol_version` 和实际 HTTP 请求证据。
- 现代 request-scoped SSE cancel 可到达 async handler；现代 `json_response=True` 的负向对照确实不会产生 handler cancellation。
- Legacy `notifications/cancelled` 被观察；legacy `stateless_http=True` 的负向对照与 sessionful 路径区别记录。
- 保存真实协议版本与事件，不只记录配置值。

## Day 3 — Protocol-aware HTTP Proxy

Implement:
- POST proxy、header/body validation、SSE streaming forward。
- 记录 client disconnect 与 upstream disconnect 两个独立事件。
- 无故障透传测试。
- 代理超时与连接断开测试。
- 不修改业务参数。

Acceptance:
- 正常调用的结构化响应与无 Proxy 路径语义相同。
- SSE 不被整体 buffer。
- downstream disconnect 是否传播 upstream 有实测结论。

## Day 4 — Fault Scheduler + Three Faults

Implement three fault cases:
1. `gateway_cancel_before_commit`: 关闭响应流发生在业务提交前。
2. `post_commit_response_loss`: 效果已提交，再丢弃响应。
3. `detached_late_commit_with_read_lag`: 持久化后台任务延迟提交，同时状态查询读模型暂时不可见。

Fault injection owner 必须标明：
- Proxy: 只控制请求/响应/连接。
- Reference Server/Payment Simulator: 控制延迟 commit / detached task。
- Read Model: 控制可见性延迟。

Acceptance:
- 固定 Seed 重复 10 次，事件门控顺序与 Oracle final result 相同；墙钟触发时间记录实际值，不承诺完全相同的 OS 调度时间。
- 不把 Proxy-only 能力误写成可控任意数据库 commit。

## Day 5 — Correlation IDs + Contract Engine

Implement:
- `run_id`、`logical_action_id`、`attempt_id`、`mcp_request_record_id`、`jsonrpc_request_id`、`server_execution_id`、`effect_id`。
- `refund_case_id` 是稳定业务身份。
- Semantic Payload Fingerprint。
- same-key same-payload / same-key changed-effect-payload test。
- Oracle baseline/final snapshot diff。

Acceptance:
- Agent 换新 JSON-RPC Request ID，仍可通过 logical action / refund_case_id 关联同一意图。
- 没有足够证据时，correlation 标为 UNKNOWN/HEURISTIC。
- 同 Key 异参拒绝且没有新 effect。

## Day 6 — Two Lanes + 2×2 deterministic experiment

Lane A: Scripted Agent（固定 retry/query policy，必须完成）。
Lane B: One real LLM Agent（P1 可选观察项；明确模型名/版本/温度/预算/工具 Schema；API Key 由开发者自行配置；不作为 PoC 通过条件）。

2×2 controlled service strategy:
- A: no downstream stable key + blind retry.
- B: no downstream stable key + reconcile before retry.
- C: stable business idempotency key + blind retry.
- D: stable business idempotency key + reconcile before retry.

注意：这四组对照要在 Deterministic Agent 下完成因果对照；Real LLM 作为另一个行为观察通道，不强行保证 2×2 每个因素都能被模型策略严格控制。

Acceptance:
- 保存所有原始事件/Oracle 快照/场景版本。
- 每次实验都能区分 expected、observed、unknown。
- 模型结果不强制制造失败。

## Day 7 — Competitor parity test + report

对照以下已公开工具：
- Agent Effects Testkit
- CATT
- MCP Failure Lab
- AgentCheck

对每个工具实际运行可用 quickstart，记录日期、版本/commit、命令、输出。比较的不是 README 宣称，而是能否完成以下 exact workflow：

1. 使用指定 MCP protocol profile 发起状态写操作。
2. 在请求级流关闭/取消时观察 Server cancellation。
3. 在服务端指定 commit phase 之后丢弃响应。
4. 在 read-lag 条件下执行 Late Commit。
5. 使用独立 Oracle 查询 durable effect。
6. 生成包含 protocol event 与 backend effect 的统一因果时间轴。

Acceptance:
- 生成 `POC_REPORT.md` 和一张 competitor parity matrix。
- 若现有项目已能完成所有步骤，停止“独立工作台”差异化假设；考虑为上游开发协议适配器/测试扩展。

## PoC 必须输出的文件

- `environment.json`
- `scenario.yaml`
- `contract.yaml`
- `events.jsonl`
- `oracle_snapshots.jsonl`
- `report.html`
- `POC_REPORT.md`
- `competitor-parity.csv`
- `reproduce.sh`

## PoC 的红线

- 不接真实支付提供商。
- 不为了截图而伪造数据。
- 不声称任何 frontier model 必然触发重复退款。
- 不用 `asyncio.shield` 作为通用生产修复结论；只可在 reference fixture 里作为某种 task lifecycle 实验。
- 不把“status 暂时 Not Found”判为“未提交”。


**Status safety rule:** `get_refund_status` 返回无 job row，不足以证明请求没有在途；只有 Proxy 证明未 upstream dispatch，或服务端提供线性化 operation registry / bounded acceptance fence 时才可分类为 `NOT_DISPATCHED`。否则结果为 `UNKNOWN`，不能重试。
