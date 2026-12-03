# Start Here — Coding Agent Handoff

你是 ActionSemantics Lab 的主开发 Agent。这个包不是灵感草稿，而是产品、架构、协议、接口、测试和项目计划的初始基线。你的目标是把它实现成可运行、可测试、可演示、可自托管的完整工程产品。

> **验收语言：** 唯一的验收口径是 `docs/05_plan/acceptance_gates.md`（Gate 0–7）与 `docs/05_plan/GATE_MAP.md`。本文件下面的“实施阶段”只描述实现顺序，不是第二套 Gate。

## 0. 第一原则

**不要重新选题，不要扩大范围，不要把产品改造成通用 Agent/Harness。** 当前定位是：

> MCP Stateful-Write Lifecycle & Commit-Boundary Testing Workbench（仅针对明确声明的 Streamable HTTP profile 和 stateful-write 场景做行为检查，不是完整 MCP 官方 conformance suite 或认证工具）。

产品验证有状态 MCP 写操作在协议生命周期事件（cancel/disconnect/retry/redelivery）和业务提交边界（before commit / after commit / late commit）下是否保持契约一致，并由独立 Oracle 核验真实业务效果。

这不是对全球原创性的声明。必须持续对照 `docs/02_research/competitive_landscape.md`，避免复制现有项目。

## 1. 必读顺序

1. `AGENTS.md`
2. `docs/05_plan/contract_freeze_2026-12-03.md`（冻结决策记录）
3. `docs/05_plan/GATE_MAP.md`（Gate ↔ Epic ↔ Milestone）
4. `docs/05_plan/acceptance_gates.md`（唯一验收语言）
5. `docs/01_product/PRD.md`
6. `docs/02_research/competitive_landscape.md`
7. `docs/02_research/reuse_register.md`
8. `docs/02_research/decision_history.md`
9. `docs/03_architecture/system_architecture.md`
10. `docs/03_architecture/protocol_matrix.md`
11. `docs/03_architecture/event_catalog.md`
12. `docs/03_architecture/data_model.md`
13. `docs/03_architecture/state_model.md`（状态/结果/ID 冻结语义）
14. `docs/03_architecture/security_threat_model.md`
15. `docs/08_operations/local_authentication.md`
16. `docs/04_api/effect-contract.schema.json` 和 examples
17. `docs/05_plan/7_day_poc.md` 与 `docs/05_plan/task_backlog.yaml`

## 2. 开始开发前必须完成的动作

- 建立实际代码仓库目录结构和 `pyproject.toml` / `package.json`。
- 必读 `docs/08_operations/local_authentication.md`；不得实现无认证 Control API，不得把 API bearer token 暴露给浏览器。
- 维护并更新现有的 `docs/IMPLEMENTATION_STATUS.md`（不要覆盖模板），逐项记录需求状态、PR/commit 和测试证据。
- 运行环境检查：Python、Node、Docker、PostgreSQL、MCP SDK v2。
- 将所有依赖固定到 lockfile；不可依赖浮动 `latest`。
- 创建一个最小端到端测试：脚本 Agent 调用退款 MCP Tool，后端账本提交，Oracle 独立读到账本。
- 在完成该测试前，不要先做漂亮 Dashboard。

## 3. 实施阶段（不是第二套 Gate）

**阶段 0（acceptance Gate 0）— Architecture/Protocol Spike**

- 使用 `mcp==2.3.0`（创建 lockfile 前重新核对官方 latest）验证 `MCPServer` 和 `Client` API；同时 pin `uv.lock`。
- 用同一 `streamable_http_app()` 验证现代 `Client(mode="auto")` 与 `Client(mode="legacy")`；现代版本 pin 可选，但它不做 discovery，不能代替协商测试。
- 现代 request-scoped SSE cancellation 测试显式使用 `json_response=False`；增加 `json_response=True` 作为预期不触发 handler cancellation 的负向对照。
- Legacy 取消测试显式使用 `stateless_http=False`；增加/记录 `stateless_http=True` 会关闭 legacy back-channel 的负向对照。Legacy session 只保存在 server 进程内，MVP 固定单 worker。
- 验证现代 request-scoped SSE 流关闭时服务端 cancellation handler 的真实行为；另验证 legacy timeout/cancellation notification，不混淆两代语义。
- 做一个**最小无故障透明 Proxy spike**：只验证 JSON/SSE 增量转发、不改写 JSON-RPC ID/业务参数、first-byte 早于 completion。严格 Header/Body 校验不在 Gate 0，放到阶段 2/Gate 2。
- 验证代理断开客户端流时能否传播上游中断；不要预设会传播。
- Gate 0 结束后先做 early competitor parity probe（ASL-0007），再进入阶段 1。

**阶段 1（acceptance Gate 1）— Refund Reference Environment**

- PostgreSQL 中建立订单、退款 Case、幂等记录、支付效果账本。
- MCP Server 暴露 `issue_refund`、`get_refund_status`，以及最终一致读模型 `get_refund_summary`。
- Oracle 使用只读数据库账号核实效果；显式列查询，不用 `SELECT *`。
- 所有操作只能发生在本地测试数据中。

**阶段 2（acceptance Gate 0 spike → Gate 2 full）— Protocol-aware Proxy**

- 透明转发 HTTP POST 和 SSE 响应。
- 记录协议版本、方法、工具名、请求 ID、时间戳和流结束原因。
- 解析 Header 进行路由，但使用 Body 作为 JSON-RPC 权威载荷；校验两者一致（严格校验在此阶段，不在 Gate 0）。
- 支持无故障透传、下游断开、响应丢弃、请求超时、显式重复投递。

**阶段 3（acceptance Gate 2）— Controlled Commit Faults**

- 区分 Proxy 可注入故障和 Reference Server / Payment Simulator 必须注入的服务端故障。
- Late Commit 必须由服务端测试 Hook / 持久化任务控制，不得谎称仅靠 Proxy 可控制任意外部数据库提交。
- 所有故障必须有固定 Seed、event gate、相对 delay、计划触发时间和实际触发时间；不得只靠 wall-clock sleep 推断 commit phase。
- 四类 P0 故障家族：Before Dispatch、Gateway Cancellation、Post-Commit Response Loss、Detached Late Commit + Read Lag。

**阶段 4（acceptance Gate 3 + Gate 4）— Effect Contract + Oracle + Causal Correlation**

- 先生成 `logical_action_id`，每次调用再生成 `attempt_id`。
- MCP request ID 只是协议请求身份；不能当作业务幂等键。
- `effect_id` 由业务后端产生。
- 如果不能可靠关联，结果标记为 `unknown` / `heuristic`，不得伪装成确定因果关系。
- Contract Evaluator 把 invariants 应用到 Oracle snapshot，生成 PASS/FAIL/UNKNOWN、violations 和证据 ID。

**阶段 5（acceptance Gate 4/5；LLM 非门）— Deterministic + optional Real LLM lanes**

- 确定性 Agent 是系统正确性基线，必须完成。
- Real LLM Agent 是行为测量对象，P1 可选；不得假定模型必然重试或必然失败；不进 required CI、不作为 Gate 通过条件。
- 实验输出记录模型名、版本、参数、提示词版本、工具 Schema、预算和时间。

**阶段 6（acceptance Gate 5 + Gate 6）— Web UI / Reports / CI**

- 三个核心视图：Scenario & Contract Lab、Three-Lane Effect Timeline、Reliability Matrix & CI Report。
- 先完成可用的数据流和静态历史 Replay，再做动效。
- 完整 Compose、BFF 认证/CSRF、SSRF、权限负向测试在 Gate 6 收口。

## 4. 不可违反的约束

- 禁止连接真实支付、生产订单、真实邮件、真实部署或其他生产副作用系统。
- 默认仅允许 localhost / Docker Compose 网络中的测试目标。
- 不允许把用户 API Key、Authorization header、Cookie、完整敏感请求体写入日志或报告。
- Oracle 凭证只读，不与 Agent/Proxy 共享。
- 不暴露 Docker socket 给被测 Agent 或被测 MCP Server。
- 不提供“Exactly-once 保证”宣传。只能报告观测到的效果与契约符合性。
- 不通过 Proxy 静默修改被测请求的业务参数、添加业务幂等键或替 Agent 修复行为。任何干预都必须显式显示在 Scenario 配置和报告中。
- 不把 OpenTelemetry Trace ID 当成逻辑操作 ID 或幂等键。
- 不把“读不到记录”自动解释为“没有提交”；读滞后场景应允许 `unknown/pending`。
- 不因 LLM 单次失败而宣称系统普遍脆弱；报告样本数和不确定性。

## 5. 对竞品的处理

- Agent Effects Testkit：作为 commit-boundary + final-state assertion 最近邻；先复现其 lost-ack 基准，明确本项目对 MCP wire/cancellation 层增加了什么。
- CATT：作为 MCP + real agent + service-side outcome check 最近邻；认真检查它的当前实现和 roadmap，不能只看 README。
- MCP Failure Lab / Observatory：作为 MCP transport/protocol fault 最近邻；先跑其已有故障用例做对照。
- AgentCheck：作为 reproduce/intervene/mitigate MCP workbench 最近邻。
- LIMBO / IdempotencyBench / CRM-Agent-Bench / ConsequenceBench：作为学术/评测基线，不重新造同一套 Benchmark。
- Locus：仅作为研究对照对象；v1 不实现 Locus adapter，backlog 中为 P2 research-only。

每次竞品更新都记录日期、版本、当前实现/计划/实验的区分。README 承诺不等于可运行功能。

## 6. 完成定义

每个功能必须同时有：代码、自动化测试、错误路径处理、日志/事件、文档和可复现运行指令。只做 UI mock、只写 README、只生成伪数据，不算完成。
