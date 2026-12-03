# 参考复用清单（Build / Reuse / Compare）

目标：不重复造成熟基础设施，同时让自主研发集中在产品核心。所有引用代码必须在锁定 commit 后检查 License、NOTICE、依赖许可和代码来源。**优先使用官方 API/标准，不复制整套项目。**

| 项目/技术 | 建议 | 复用内容 | 不要做什么 | 预计阶段 |
|---|---|---|---|---|
| MCP Python SDK v2.3.0 (`modelcontextprotocol/python-sdk`) | **Build on** | `MCPServer`、`Client`、Streamable HTTP、协议协商/旧版兼容、JSON-RPC 类型 | 不手写协议全栈；不假设所有行为正确，需 profile-scoped behavior tests | Gate 0 / MVP |
| MCP official spec & conformance suite | **Use as source of truth** | 协议版本规则、Header、SSE、Cancellation、Schema | 不复制旧版/新版语义到同一个 profile | Gate 0 |
| MCP Failure Lab | **Compare / optional baseline** | 故障场景分类、连接/响应故障参考、JUnit 输出思路 | 不把它的全部故障矩阵重写；先核查它已有用例 | Day 7 |
| MCP Failure Observatory | **Compare** | 观察面板、兼容性报告结构参考 | 不把兼容性索引当成本产品独有功能 | Day 7 |
| Agent Effects Testkit (Apache-2.0) | **Baseline / optional adapter** | commit-before/after fault、state contract、failure bundle、repro pattern | 不复制核心代码或营销叙事；不声称我们首创 commit-boundary testing | Day 7 |
| CATT (MIT) | **Strong competitor baseline** | Scenario/evidence/oracle patterns、offline deterministic lane、agent runner ideas | 不重做通用 MCP consumer-agent workbench；不忽略其 M2 late-commit roadmap | Day 7 / monthly |
| AgentCheck / EMNLP 2026 | **Research baseline** | Reproduce–Intervene–Mitigate、tool response perturbation、cache replay | 不重复做 12 类普通 response perturbation 作为主要卖点 | Research |
| LIMBO | **Benchmark/reference** | Fault taxonomy、model vs contract comparisons、effect ledger concept | 不直接声称复现其 25,930 runs；不复制任务/数据未审许可证 | Research |
| IdempotencyBench | **Metric/reference** | Idempotency Violation Rate、task categories、effect ledger | 不重新包装同一个 benchmark | Research |
| CRM-Agent-Bench | **Reference** | Action/argument/order/state/protected-state assertions | 不把完整 CRM 任务集塞入 MVP | Later |
| ConsequenceBench | **Reference** | Independent readback、evidence-grounded outcomes | 不将其 development preview 描述为认证 | Research |
| Oracle Locus SDK | **Optional target adapter** | 被测 Agent Runtime、tool idempotency 与 ledger 对照 | 不复制 Locus tool ledger/checkpointer；不把其行为推断为所有 Agent 行为 | P1/P2 |
| AgentLedger / CONTINUUM | **Competitor / target adapters** | Runtime semantics、recovery vocabulary | 不再实现一个持久化 Agent Runtime | Research |
| PostgreSQL | **Build on** | Unique constraints、transactions、ON CONFLICT、read-only role、snapshot queries | 不用全库 diff 猜测某个 action 的副作用 | MVP |
| OpenTelemetry API/SDK | **Use standard API** | Trace ID、Span、events、links、context propagation | 不将 Trace ID 当 Action ID/idempotency key；MVP 不自建整套 Collector UI | P1 |
| Hypothesis | **Add later** | Rule-based Stateful Testing、shrinking | 不取代固定 Seed 的复现用例 | P1 |
| Playwright | **Use for UI E2E** | 浏览器 UI 自动测试 | 不是 MCP Proxy 或业务 Oracle | P1 |
| Pydantic + JSON Schema | **Build on** | Contract validation / API models | 不发明不兼容的重复 schema | MVP |
| FastAPI / SQLAlchemy | **Build on** | API / database integration | 不将业务不变量分散到路由 handler | MVP |

## Recommended source-reuse workflow

1. 先建立竞品 parity sheet：每一项功能都标记 `implemented` / `planned` / `research-only` / `unknown`。
2. 对最接近的三项功能运行公开 quickstart（Agent Effects、CATT、MCP Failure Lab）。保存终端输出、版本号和测试数据。
3. 对确实缺少的边界写一个最小测试，证明缺口存在，而不是凭 README 推测。
4. 只在 ADR 批准后添加第三方依赖。
5. 若复制/改动代码，记录来源 URL、commit SHA、License、修改文件、NOTICE 和 upstream issue。
6. 公开 Benchmark 只包含自己生成的合成数据或明确许可的数据；保留模型版本/成本/环境元数据。

## 不能复用的“隐性假设”

- 不要直接拿竞品 README 中的性能/成功率当作我们目标值。
- 不把 CATT 的 Roadmap 当成它已实现的 feature，也不把 planned feature 当作不存在。
- 不把 MCP SDK v2 的“兼容旧版客户端”理解为所有第三方客户端都已兼容。
- 不将 `Mcp-Name` header 视为业务参数权威源；Body 仍须解析和交叉验证。
- 不将 Locus Run 内缓存视为下游系统的跨 Run 业务幂等。


## Final QA correction: reference data boundary

The MVP 2x2 baseline deliberately disables MCP Server local idempotency so it cannot mask the effect of the downstream key. The Agent adapter either omits the key (intentional contract-deviation arm) or sends one stable key across attempts; the Payment Simulator enforces it using `provider.idempotency_records`. The authoritative effect source is `provider.refund_effects`. These services use different roles/processes/transactions but share one local PostgreSQL instance; this is not physical failure-domain isolation. The Oracle reads only the provider effect ledger and explicitly allowed read-model projection, never the provider idempotency table.
