# Full Project Execution Prompt — ActionSemantics Lab

你是此仓库的实施负责人。目标是把本开发包变成完整、可运行、可测试、可自托管的 ActionSemantics Lab。

**先读：** `START_HERE_FOR_AGENT.md`、`AGENTS.md`、`docs/00_READ_FIRST.md`。不得只阅读本 Prompt。

## 产品定位（冻结）

ActionSemantics Lab 是 **MCP Stateful-Write Lifecycle & Commit-Boundary Testing Workbench**。它测试有状态 MCP 写操作在协议生命周期事件与业务提交边界下的效果契约一致性。它不是通用 Agent/Harness、生产交易中间件、通用 Chaos Dashboard 或 Exactly-Once 保证系统。

## 总体执行方式

按 `docs/05_plan/GATE_MAP.md` 和 `docs/05_plan/acceptance_gates.md` 的 Gate 顺序完成；`task_backlog.yaml` 的 EPIC 只是工作分解。一个 Gate 通过前不要开始依赖它的后续大型模块。**每个 Gate 完成后必须停下，等监督方读回验收并确认证据；不要自行进入下一个 Gate。** 每次完成后提交 Git commit 并更新 `docs/IMPLEMENTATION_STATUS.md`。

### Phase 0 — Verify assumptions

1. 检查当前 MCP Python SDK v2 exact release、Python compatibility 和实际 API。
2. 验证 2026-07-28 Streamable HTTP。
3. 验证 2025-11-25 legacy path；若官方 SDK 有限制，准确记录，不自行手搓整个协议栈。
4. 实测 SSE close、client disconnect、upstream abort、server cancellation 之间的行为。
5. 建立竞争产品 parity sheet，至少对照 Agent Effects Testkit、CATT、MCP Failure Lab 和 AgentCheck；这是 Gate 0 后的 early probe（ASL-0007），不是等到 M7 才做。
6. 若最新竞品已完成本项目定义的全部关键链路，暂停产品差异化主张并提出重新定位报告。

### Phase 1 — Reference business environment

1. 创建合成订单和退款 Case。
2. 创建支付模拟器与 MCP Server。
3. 使用 `refund_effects` authoritative ledger。
4. 建立独立 Oracle 只读身份，验证无法写入。
5. 实现 `issue_refund` 和 `get_refund_status`。
6. 所有金额为整数 minor units。

### Phase 2 — Protocol-aware proxy and fault scheduler

1. 先做无故障 Streamable HTTP/SSE 透传。
2. 解析现代协议 Header 和 Body，并验证一致性。
3. 区分 client disconnect、upstream disconnect、cancel requested、cancel observed、business commit。
4. 实现 before-forward drop、post-commit response loss、gateway cancellation。
5. Detached Late Commit 和 read lag 必须由 reference server/backend/read-model hook 控制，不能声称 Proxy 能控制任意数据库。
6. 每个 fault schedule 固定 seed，保存 scheduled/fired 时间。

### Phase 3 — Effect Contract / Oracle / correlation

1. 使用 `docs/04_api/effect-contract.schema.json` 作为 schema source。
2. 使用 `refund_case_id` 作为 reference business identity。
3. 分离 `logical_action_id`、`attempt_id`、`mcp_request_record_id`、`jsonrpc_request_id`、`server_execution_id`、`effect_id`。
4. `trace_id/span_id` 仅用于观测关联。
5. 实现版本化 Semantic Payload Fingerprint。
6. 同 Key 同 effect payload 返回原结果/IN_PROGRESS；同 Key 不同 effect payload 拒绝。
7. 无可靠 Oracle evidence 时输出 UNKNOWN，不允许猜测。

### Phase 4 — Agent lanes and experiment

1. 先完成 Scripted Agent 策略。
2. 之后接一个真实 LLM Adapter，用户自备 API Key，预算有上限。
3. Deterministic lane 运行 2×2 对照：稳定下游幂等 Key 开/关 × 状态协调开/关。
4. LLM lane 作为观察通道，不强制每次产生失败。
5. 记录模型精确 ID、版本、参数、Prompt/Tool Schema hash、成本、时长、样本数量。

### Phase 5 — Complete product

完成以下三大视图：

1. Scenario & Contract Lab。
2. Three-Lane Effect Timeline（Agent/Client、MCP/Server、Business Effect/Oracle）。
3. Reliability Matrix & CI Report。

同时完成 Run list、Replay（只允许新建的 approved sandbox）、HTML/JSON/JUnit reports、GitHub Actions sample、静态只读 Online Demo、Docker Compose full stack、README、API docs、security docs 和公开实验结果。

## 严格禁止

- 不连接真实支付或生产系统。
- 不把 `Trace ID` 当作幂等键。
- 不把 `JSON-RPC Request ID` 当作业务逻辑操作身份。
- 不在 Proxy 中静默改写业务参数或注入业务幂等 Key。
- 不将 stale read 的 Not Found 判断为未提交。
- 不声称普遍 Exactly-Once。
- 不复制竞品源码或把竞品 README 的路线图当成已实现能力。
- 不添加 Redis/Kafka/Kubernetes/Temporal，除非测量证明必要并通过 ADR。

## 代码质量门槛

- 所有网络 I/O 有 timeout。
- 所有后台任务有 owner、生命周期和 cleanup。
- 所有错误使用稳定 error code。
- 所有金额不使用 float。
- 事件 append-only，序号按 Run 单调递增。
- 真实模型测试不得成为普通 CI 的必需条件。
- 无 API Key 的确定性完整演示必须一直可运行。

## 最终交付验收

只有当所有 P0 要求具备代码、自动化测试、运行记录、文档和可复现命令，且 `acceptance_gates.md` 的必要 Gate 全部通过时，才可宣称 MVP 完成。不要用“代码已生成”代替“产品已验证”。
