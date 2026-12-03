# 技术背景与关键研究结论

## 1. 业务问题的本质：请求结果不等于业务效果

一次远程写操作至少有四个不同事件：

1. **Intent**：用户希望发生什么（例如对 refund case `CASE-123` 退款 50.00 USD）。
2. **Request**：客户端向 MCP Server 发起某次协议调用。
3. **Execution / Commit**：Server 或下游服务执行了写操作并提交。
4. **Acknowledgement**：结果响应成功送达并被客户端接收。

失败可能发生在任何相邻事件之间。响应丢失只说明调用方没有收到结果，不代表业务没有提交。断开连接/取消也不能自动回滚已提交的外部效果。

因此测试必须分别记录 transport evidence、server execution evidence 和 backend effect evidence。

## 2. MCP 2026-07-28 重要变化

官方 2026-07-28 revision 对 Streamable HTTP 的关键变化包括：

- 请求按独立 HTTP POST 发送。
- 移除协议级 Session（不再依赖 `Mcp-Session-Id`）。
- 移除 GET stream endpoint 和 `Last-Event-ID` resumability。
- 新请求携带版本/能力元信息；现代流程使用 `server/discover`，不使用旧 `initialize` 握手。
- HTTP 请求使用 `Mcp-Method` / `Mcp-Name` 路由 Header。
- 每个 Request 的 SSE stream 只承载该请求相关通知和最终响应。
- 对 Streamable HTTP，关闭请求响应 SSE stream 是该请求的取消信号；不能把它解释为业务事务回滚。
- 每个现代 POST 都必须携带 `MCP-Protocol-Version`，且与 Body `_meta.io.modelcontextprotocol/protocolVersion` 一致；`Mcp-Method` 对所有请求必需，`Mcp-Name` 对 `tools/call`、`resources/read`、`prompts/get` 必需。
- `Mcp-Name` 与 `Mcp-Param-*` 在不安全 ASCII header value 时使用精确小写 Base64 sentinel `=?base64?{...}?=`；服务器比较前必须解码。`Mcp-Param-*` 仅对应工具 Schema 中的 `x-mcp-header` 注解，不是通用业务 metadata。
- `HeaderMismatch` 是 HTTP 400 + JSON-RPC -32020。现代请求可以返回 JSON 或 request-scoped SSE；只有真实 SSE 流关闭才验证 stream-close cancellation。
- 2025-11-25 客户端仍可能使用旧 Session / initialize 路径，需要兼容测试。

来源：
- https://blog.modelcontextprotocol.io/posts/2026-07-28/
- https://github.com/modelcontextprotocol/modelcontextprotocol/blob/main/docs/specification/2026-07-28/basic/transports/streamable-http.mdx
- https://github.com/modelcontextprotocol/python-sdk/blob/main/docs/whats-new.md

### 对产品设计的影响

- Proxy 必须理解 HTTP streaming lifecycle，不能把 SSE 当普通 JSON 响应缓冲。
- `Mcp-Method` / `Mcp-Name` 可用于初步路由，但 Body 才是工具参数权威来源；需校验 Header 与 Body 一致。
- 现代和旧版 Cancellation 行为必须分 profile 记录，不允许用一个“disconnect”标签掩盖不同机制。
- 新版无协议级 Session 不代表业务系统无状态；业务幂等身份必须显式存在于工具契约/后端。
- 旧客户端兼容是一个测试维度，不代表所有 SDK/客户端实现都已自动正确适配。

## 3. Python MCP SDK v2（2026-12-03 选定起点）

官方 release 页面在 2026-12-03 将 `v2.3.0` 标记为 Latest；它高于最初草案中的 v2.0.0，因此开发包的初始精确 pin 更新为 `mcp==2.3.0`。创建应用 lockfile 前仍需重新检查官方 Release，并通过 Gate 0 记录实测结果。

- v2.0.0 是 v2 稳定线的起点，支持 2026-07-28 现代协议，并可服务 handshake-era 客户端。
- v2.3.0 release 要求 `httpx2>=2.10.0`；新增 `max_sse_event_size`，默认每个 SSE event 1 MiB。
- v2.3.0 的 `Client.call_tool` 在 `HeaderMismatch`（-32020）后会重新列出 Tools 并重试一次；该次重试必须记录为 `CLIENT_SDK`，不得误算为 LLM Agent 自主重试。
- `Client(target)` 默认 auto：先尝试 `server/discover`，无法识别旧服务时回退到 `initialize`。`Client(mode="legacy")` 强制 handshake-era；`Client(mode="2026-07-28")` 固定现代版本但不做服务器发现。每次 Run 必须保存真实 `client.protocol_version` 和协议事件。
- `x-mcp-header` 的工具参数注解由 SDK 校验；v2.3.0 对合法类型有约束。第一版只使用官方支持并经过集成测试的注解，不自行扩展。

推荐起始依赖 pin：`mcp==2.3.0`。`httpx2` 通过 SDK 约束解析并写入 lockfile；不要在应用配置中使用浮动 `mcp>=2`。如果 Gate 0 发现 v2.3.0 不满足所需取消/旧版行为，记录 ADR 后再升/降级，不要暗中换版本。

来源：
- https://github.com/modelcontextprotocol/python-sdk/releases
- https://github.com/modelcontextprotocol/python-sdk/blob/main/docs/protocol-versions.md
- https://github.com/modelcontextprotocol/modelcontextprotocol/blob/main/docs/specification/2026-07-28/basic/transports/streamable-http.mdx

## 4. SEP-3182：Request Idempotency

SEP-3182 曾提出在 `tools/call` 中为重试增加 `idempotencyKey`，以便服务器识别潜在重复操作并返回原结果。它指出了一个真实缺口：响应丢失后，客户端无法区分请求未到达与请求已执行但响应丢失。

截至研究日期，该提案没有成为 2026-07-28 核心规范中的正式通用幂等机制。ActionSemantics 不应伪造协议级字段，而应通过业务工具契约测试服务端自行定义的稳定幂等身份。

来源：
- https://github.com/modelcontextprotocol/modelcontextprotocol/pull/3182

## 5. LIMBO：Where Does Exactly-Once Live?

Microsoft Research 论文提出 LIMBO：六种服务、12 类故障，25,930 个实验 episode，比较模型、Harness 和 Tool Contract 对重复副作用的影响。

论文关键结论（只作为其受控模拟设置下观察）：

- 能即时 read-back 的 lost acknowledgement 场景中，前沿模型重复较少。
- 请求仍在途、读回不可见或传输重复投递时，重复副作用明显上升。
- 下游 Tool Contract/幂等 Key 对部分故障非常重要。
- 验证策略在 late commit 且没有最大 in-flight time bound 时无法证明 Exactly-Once。
- Agent 在重复副作用发生后仍可能向用户报告成功。

来源：
- https://arxiv.org/abs/2609.29095
- https://www.microsoft.com/en-us/research/publication/where-does-exactly-once-live-model-harness-and-tool-contract-effects-on-duplicate-side-effects-in-llm-agents/

### 对产品设计的影响

- 不能仅做“丢响应后立即 read-back”作为唯一 PoC；必须包含 late commit + read lag / in-flight unknown。
- 不将论文百分比当成本产品必然复现的成功率。
- 将 Deterministic Agent 与 Real LLM Agent 分开：前者验证测试系统，后者测行为分布。
- 业务幂等 Key 必须在同一逻辑动作所有重试中保持稳定。

## 6. Idempotency Is Not Recovery

2026-11 的相关研究强调：幂等、durable action ledger、崩溃恢复和 post-crash reconciliation 是不同保障层。单独有一个 ledger 不足以消灭外部系统成功后、本地记账前的崩溃窗口；下游系统的稳定 idempotency key 或可核验状态查询仍然重要。

来源：https://arxiv.org/abs/2611.23353

## 7. Oracle Locus SDK 的 Idempotency 范围

Locus 文档说明：

- `idempotent=True` 在同一次 `agent.run()` 里根据工具名和 canonical arguments 复用调用结果。
- Tool Effect Ledger 可将工具调用记录写入 thread checkpointer，辅助同一 turn 的恢复。
- 新 Turn 的记录作用范围与恢复路径不同。
- 如果外部支付已成功、进程在本地 ledger 写入前崩溃，仍可能再次执行；文档因此建议使用下游稳定业务 Key。

来源：https://github.com/oracle/locus/blob/main/docs/concepts/idempotency.md

### 对产品设计的影响

Locus 是一个非常好的可选被测 Runtime。ActionSemantics 不实现同样的 loop cache/ledger；它通过 Oracle 和 commit-boundary fault 验证 Locus/其他 Agent Runtime 的效果边界。

## 8. 业务幂等与 Semantic Payload Fingerprint

一个幂等 Key 应绑定一个明确的业务意图，而不是简单绑定某次网络请求。

- `logical_action_id` / `refund_case_id`：描述同一用户业务意图。
- `attempt_id`：每次尝试不同。
- `jsonrpc_request_id`：每次 JSON-RPC 请求身份；`mcp_request_record_id` 是本产品的内部记录 UUID。
- `idempotency_key`：业务 Server 用来去重同一操作的稳定身份。
- `effect_id`：后端实际产生的副作用记录。

对于同一 Key：

- 相同业务效果参数：返回原结果或 In Progress，不重复执行。
- 不同业务效果参数：拒绝（例如 domain error `IDEMPOTENCY_KEY_PAYLOAD_MISMATCH`）。
- 诊断字段（trace ID、attempt ID、时间戳）通常不参与 payload fingerprint。
- 可选描述字段（reason）是否参与，由合同明确决定。

财务金额使用整数最小单位（例如 5000 cents）或 Decimal，避免浮点歧义。Canonical JSON 应明确处理 Unicode、数字、数组顺序和可选字段；不要将普通 `json.dumps(sort_keys=True)` 无条件宣称为 RFC 8785 JCS。

## 9. Causal Trace 与 OpenTelemetry

OpenTelemetry Trace/Span 用于分布式观测关联，但 Trace ID 不等于业务操作身份。重试可能生成新的 Trace，也可能跨 Trace；同一个业务意图可能包含多个请求和多个 Effect。

因此事件模型要同时保存：

- 显式业务 ID（run/action/attempt/effect）。
- MCP JSON-RPC Request ID。
- Server Execution ID。
- trace_id / span_id（如可获得）。
- 关联方法与置信度。

来源：https://opentelemetry.io/docs/concepts/signals/traces/

## 10. PostgreSQL 与并发幂等

使用数据库唯一约束、事务和 `INSERT ... ON CONFLICT` 建立参考业务服务的原子去重逻辑。PostgreSQL 文档指出 `ON CONFLICT DO UPDATE` 可保证单条语句的原子 INSERT/UPDATE outcome；这不代表跨外部服务的整个分布式事务自动原子。

来源：https://www.postgresql.org/docs/current/sql-insert.html

## 11. Hypothesis Stateful Testing

MVP 首先采用固定 Seed 的确定性 Fault Scheduler，保证已知故障可以重放。随后可用 Hypothesis Rule-Based Stateful Testing 探索一串有状态动作（create/retry/cancel/query/commit）的组合。它和固定故障脚本互补，而不是互相替代。

来源：https://hypothesis.readthedocs.io/en/latest/stateful.html

## 12. 设计原则总结

1. Request timeout ≠ operation failed。
2. Stream cancellation ≠ business rollback。
3. JSON-RPC Request ID ≠ logical action ID。
4. Trace ID ≠ idempotency key。
5. Same Key + different effect payload must not silently reuse result。
6. Not found in an eventually consistent read model ≠ definitely not committed。
7. Agent final text ≠ independent business truth。
8. Proxy fault injection ≠ arbitrary database commit control；服务端 commit delay 需要受控 Hook 或可注入 fixture。
9. Exactly-once is not a feature the platform can promise; only contract-scoped observations and test evidence are defensible。


### Python SDK cancellation 配置注意事项（必须执行）

官方 v2 cancellation 文档有两个会让取消测试失效的开关：现代连接使用 `json_response=True` 时 handler 不会收到请求取消；legacy 使用 `stateless_http=True` 时 handler 也不会收到相应的取消语义。参考服务的现代取消场景必须保持 request-scoped SSE（`json_response=False`）；legacy cancellation 场景保持 sessionful 路径（`stateless_http=False`）。另外 legacy Session 保存在 SDK server 进程内，单 Worker 是 MVP 的必要约束，多 Worker 需要粘性路由。以上是 SDK 具体行为，不应被误写成 MCP 协议对所有实现的统一限制。
