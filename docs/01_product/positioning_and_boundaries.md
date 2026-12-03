# 产品定位、边界与差异化假设

## 定位句

**ActionSemantics Lab** 是一套面向 MCP Server 开发者的 **MCP stateful-write lifecycle and commit-boundary testing workbench**。它针对明确声明的 Streamable HTTP profile，测试传输/取消生命周期与后端业务提交之间的语义一致性；它不是完整 MCP conformance suite 或官方认证工具。

## 为什么不是通用 Agent Testing

通用 Agent Testing 的问题空间包括任务完成率、回答质量、工具选择、Prompt Injection、浏览器执行、长期记忆、模型成本等。ActionSemantics 不试图覆盖所有这些维度。首要问题被限定为有状态写操作：一次用户逻辑意图经过一次或多次 MCP 请求后，真实业务效果究竟发生了几次、处于什么状态、是否符合工具声明的业务契约。

## 产品服务对象

- MCP Server maintainer / tool provider。
- AI platform / Agent runtime engineer。
- QA、SRE、integration engineer。

## 与竞品的区分假设（需持续验证）

### 对 Agent Effects Testkit

- 复用/对照其 `timeout_before`、`timeout_after_commit`、最终状态断言、portable failure bundle 思路。
- 本产品重点补充 MCP Streamable HTTP 请求流和协议版本生命周期的验证，并把 commit phase 故障与真实 MCP transport path 对齐。
- 不复制它的 Python callable testkit；应考虑将其作为外部 CLI/benchmark baseline。

### 对 CATT

- CATT 已经支持 MCP Server 的 Scripted/Model-driven Consumer Agent 测试、服务端结果核验、Evidence 和 build comparison；它的公开规格还规划了 confirm 后 timeout 的事务场景。
- ActionSemantics 不应再做一个通用 Consumer Agent 模拟器或 MCP 服务接入测试平台。
- 本产品更窄：协议 revision/lifecycle、HTTP response-stream close cancellation、header/body consistency、server commit phase、read-model visibility 与业务 effect Oracle 的联动测试。
- CATT 的功能会继续演进；每个 milestone 必须跑最新 CATT 对照，不可仅引用当前 README。

### 对 MCP Failure Lab / Observatory

- 复用其协议测试和故障分类作为测试参考。
- 本产品的核心证据还必须包含 commit phase 与独立 business effect。
- 不重新实现全部 MCP conformance suite；使用官方 SDK / conformance tooling，并将本产品限制在 stateful-write lifecycle 与 commit-boundary path。报告必须明确 profile、测试覆盖范围和未覆盖项。

### 对 AgentCheck

- 它是 Reproduce–Intervene–Mitigate 的 MCP workbench，重点对响应进行 12 种扰动、缓存匹配调用并重放后续真实调用。
- 本产品不以通用 tool-response perturbation 或 Prompt Injection 为卖点，而以协议取消/提交边界和真实业务副作用作为测试对象。

### 对 Locus / AgentLedger / CONTINUUM

- 这些是 Runtime / Agent-side reliability mechanisms。ActionSemantics 可以把它们作为待测客户端/被测策略，但不复制它们的 durable ledger 或 runtime guard。

## 产品差异化的四层证据

1. **Protocol evidence**：具体协议 revision、HTTP headers、SSE lifecycle、cancel event 和连接关闭。
2. **Execution evidence**：Reference Server / Payment Simulator 实际进入了哪个 commit phase。
3. **Effect evidence**：独立 Oracle 从后端账本读取的 effect count/status/amount。
4. **Causal evidence**：通过 explicit IDs / business case ID / trace metadata 关联；没有证据时降级为 heuristic 或 unknown。

## 不可使用的营销表述

- “世界上第一个 Agent Exactly-Once 平台”。
- “保证 Exactly-Once”。
- “所有 MCP Server 都可以透明注入数据库提交故障”。
- “无侵入地知道任意第三方后台发生了什么”。
- “顶级模型在 Late Commit 下必然重复退款”。

## 可使用的表述

- “测试 MCP stateful write tools 在指定协议生命周期和故障条件下的业务效果一致性”。
- “通过独立 Oracle 观察 reference/staging backend 的真实效果”。
- “在受控环境下重复执行并分析协议断连、取消、迟到提交和重试”。
- “报告观察到的副作用、未知状态和契约违反，而不是宣称普遍 Exactly-Once”。
