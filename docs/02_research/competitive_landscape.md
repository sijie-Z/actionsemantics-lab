# 竞品与相关研究地图（截至 2026-12-03）

> 本文用于防止重复造轮子，不是市场规模报告。GitHub Star / commit 数、README 宣称、论文实验结果必须分开理解。所有项目均可能在研究日期之后变化；开发前应重新检查默认分支、Release、License、测试、Roadmap 和 Issues。

## 1. 结论摘要

ActionSemantics 的相关生态已经相当拥挤。它不是“没有竞品”的新类别。主要重合项目：

- **Agent Effects Testkit**：非常接近 commit-boundary failure + business invariant + final-state snapshot + reproducible failure。
- **CATT**：非常接近 MCP server + scripted/model-driven agent + service-side outcome oracle + evidence + build comparison。
- **MCP Failure Lab / MCP Failure Observatory**：覆盖 MCP 协议/传输故障、兼容性和测试观测。
- **AgentCheck**：已发表的 MCP 代理工作台，提供 Reproduce–Intervene–Mitigate、12 类工具响应扰动、缓存回放和 Agent 对比。
- **LIMBO**：强研究基线，研究模型/Harness/Tool Contract 对重复副作用的影响。
- **IdempotencyBench / CRM-Agent-Bench / ConsequenceBench**：从不同角度评估 Agent 是否让外部系统进入正确状态、是否重复产生副作用。
- **Oracle Locus / AgentLedger / CONTINUUM**：Agent Runtime 侧的去重、持久化、恢复和效果账本；本项目不应重复开发 Runtime。

**因此项目只有在协议层 cancellation/lifecycle + server commit phase + independent effect oracle 形成一个可运行的联合协议生命周期与业务效果行为测试矩阵 时，才有继续开发的理由。**

## 2. 直接相关竞品

### 2.1 Agent Effects Testkit — 最近邻（事务故障测试）

- Repository: https://github.com/eschmidt01/agent-effects-testkit
- License: Apache-2.0（以当前仓库为准）
- 研究日看到的版本/状态：公开实验 Alpha（README 描述 0.1.0a2 / 实验性质；安装说明提到 alpha tag 状态）。
- 已公开能力：`timeout_before`、`timeout_after_commit`；确定性状态与 trace contracts；sync/async callable adapter；pytest；失败缩减；integrity-checked failure bundle；HTML report；API-key-free lost-ack demo。
- README 明确不提供：Agent orchestration/model routing/prompt scoring；hosted dashboard/telemetry/model judge；production idempotency/authorization/transaction enforcement；sandbox for installed reproducer code；现阶段框架集成。
- 重合度：**非常高**（业务副作用、提交边界故障、最终状态 Oracle、可重放失败）。
- 可能的区分：MCP 线上传输协议版本/响应流取消语义，与 server-side commit lifecycle 的联合测试；需要实测证明，不可只靠产品描述。
- 复用方式：首选作为 baseline CLI；不直接复制源码；可学习它的 failure bundle、reduction、contract 设计。Apache-2.0 可允许合规复用，但必须保留 License/NOTICE、检查依赖许可，并在 ADR 中说明来源。

### 2.2 CATT — Consumer Agent Testing Tool（最近邻 MCP + Oracle 工作台）

- Repository: https://github.com/Coverage-Cat/consumer-agent-testing-tool
- License: MIT（仓库页面所示；仍需在锁定 commit 时复核）。
- 已公开能力：对 MCP server、MCP app、网站、HTTP API 运行 scripted 或 model-driven consumer agent；服务端结果核验；scenario、allowlist、approval rules、evidence、build comparison；offline scripted lane；使用私有 Oracle 或工具后验读取来核对服务效果。
- `docs/spec-v0.3` 公开设计了多个测试 lane，并列出 M2 场景：confirm transaction 后注入 timeout、判断是否重复 mutation；因此不能声称 CATT 完全不测试 late commit/副作用。
- 它的定位是 consumer-agent surrogate testing / developer workbench，范围比 ActionSemantics 更广。
- 重合度：**极高**。ActionSemantics 不得再做通用“用户给 MCP URL + 选择模型 + Oracle + 报告”的产品。
- 可能的区分：把 MCP 2025/2026 Streamable HTTP wire lifecycle、SSE disconnect cancellation、Header/Body consistency、server commit-phase observation 作为首要行为测试维度，而不是 Consumer App surrogate profiles。需要对照 CATT 当前实现与 roadmap 的具体 test case。
- 复用方式：作为强制竞品基线；参考 scenario DSL、evidence labeling、oracle interface、offline mode、license/SBOM 纪律。不要 Fork 后换皮。

### 2.3 MCP Failure Lab / MCP Failure Observatory

- Lab: https://github.com/anilloutombam/mcp-failure-lab
- Observatory: https://observatory.mcplab.dev/
- 已公开能力（以 Lab 文档为准）：通过真实 MCP client/server 路径执行协议/传输故障场景；Delay、Hang、Disconnect、Duplicate、Truncated、Malformed、Oversized 等；Observer / JSON / JUnit；兼容性和运行记录可在 Observatory 查阅。
- 重合度：**高**（MCP 协议故障、测试运行、CI 报告）。
- 可能的区分：不是通用协议故障目录，而是明确地在业务 commit phase 周围注入并验证后端 durable effects；同时比较不同协议 revision 的 cancel 与提交边界。
- 复用方式：优先作为 MCP 故障用例来源和现成基线工具，不重新实现其完整测试场景。若考虑依赖其组件，评估 API 稳定性与 License。

### 2.4 AgentCheck（EMNLP 2026 System Demonstrations）

- Paper: https://aclanthology.org/2026.emnlp-demos.64/
- Project: https://github.com/aritra741/AgentCheck（以论文链接/作者提供仓库为准，发布时复核）。
- 论文描述：把 MCP Server 作为 intervention surface；Agent 先在真实工具上运行并记录响应，再对响应注入 12 类扰动并缓存匹配调用进行 replay；之后的调用按 agent divergence 策略处理；支持 mitigate 对照。论文报告 5 个 Agent、120 个 scenario；结果是论文自有实验集的数据。
- 重合度：**高**（MCP workbench、fault injection、replay、Agent 对比）。
- 可能的区分：AgentCheck 的主轴是工具响应扰动与 reproduce-intervene-mitigate；ActionSemantics 主轴是传输请求生命周期与数据库/支付效果提交边界。仍应加入同样的 response-perturbation baseline，以免差异定义过窄。
- 复用方式：借鉴 replay determinism、缓存语义和实验设计；不把它的论文数据当作本产品 Benchmark。

### 2.5 Agent Effects / Effect Oracle / CATT 的功能重合总览

| 能力 | Agent Effects Testkit | CATT | MCP Failure Lab | ActionSemantics 目标 |
|---|---|---|---|---|
| 真实/模拟 Agent 流程 | callable actor / 可扩展 actor | scripted + model-driven | MCP client/server | deterministic + 一个真实 LLM adapter |
| MCP 协议层 | 非主轴 / 当前无框架集成 | 有 MCP lane | 主轴 | 主轴，明确 revision/lifecycle |
| commit-before/after fault | 明确支持 | 公开 Roadmap 有类似场景 | 需按 Observer 能力确认 | 明确支持并与协议事件关联 |
| 独立后端 Oracle | initial/final world snapshot | 支持 service-side check | 不是其核心定位 | Reference Postgres Oracle + adapter contract |
| stream-close cancellation | 不是公开核心 | 需要实测确认 | 应检查实现 | 核心测试轴 |
| 2025/2026 revision matrix | 非核心 | Protocol lane/版本需实测 | 应检查支持 | 核心测试轴 |
| 三轨因果 Trace | 可导出事件/报告 | evidence/run record | protocol events | Agent / MCP / Backend 对齐 |
| 失败缩减 | 支持 | 需核查当前功能 | 有场景回放，不等同状态缩减 | P1，考虑复用方法 |

## 3. 研究/Benchmark 基线

### 3.1 LIMBO — Where Does Exactly-Once Live?

- Microsoft Research / arXiv: https://arxiv.org/abs/2609.29095
- 研究：六种服务、十二种故障模式、25,930 episodes、九个模型、三个 Harness。
- 重要观察：模型/Harness/Tool Contract 对不同故障的影响不同；late commit 和 redelivery 在读回不可确定时容易出现重复副作用；下游幂等 Key 很重要。
- 使用方式：采用其故障类别和实验设计作为研究参考；不能把其论文值当作本项目真实客户生产概率；可将其 benchmark 结果作为引用/对照，但不复制其数据集/代码而不看许可。

### 3.2 IdempotencyBench

- Repository: https://github.com/gssanjana4/idempotencybench
- 已公开设计包括确定性任务网格、ground-truth effect ledger、重试/重复副作用指标。
- 使用方式：参考 IVR / over-execution 指标；对照任务类别；不要重新发布同一任务网格作为“原创 benchmark”。

### 3.3 CRM-Agent-Bench

- Repository: https://github.com/salesforce-misc/crm-agent-bench
- 公开描述 555 个有状态多轮任务、九个业务领域、36 个能力标签；任务有动作/参数/顺序/响应/最终状态/受保护状态检查。
- 使用方式：参考业务契约评测、protected state、不只看最终回答；不把完整 CRM benchmark 纳入第一版。

### 3.4 ConsequenceBench

- Repository: https://github.com/yuvin-labs/consequencebench
- Development Preview，使用 evaluator-owned world 和 independent readback 来评价 agent 是否让外部世界进入正确状态。
- 使用方式：参考 world-state / evidence-based evaluation；不可将其 development preview 描述成生产认证。

## 4. Runtime / SDK 参考对象

### Oracle Locus SDK

- Repository: https://github.com/oracle/locus
- Idempotency docs: https://github.com/oracle/locus/blob/main/docs/concepts/idempotency.md
- 官方文档区分：Run 内 `(tool name, arguments)` 去重、持久化 Tool Effect Ledger、下游业务系统稳定幂等 Key。相同调用在同一 Run 的记录范围内可复用；跨新 Turn 的去重范围不同；外部成功但本地 Ledger 尚未落盘的窗口仍需下游系统幂等。
- 使用方式：把 Locus 作为可选被测 Agent Runtime；做一次 adapter spike；不要复刻它的 ledger/checkpointer。

### AgentLedger / CONTINUUM

- AgentLedger: https://github.com/yaogdu/AgentLedger
- CONTINUUM: https://github.com/Under-Research-Labs/CONTINUUM
- 这些项目覆盖 Durable Runtime、Tool Ledger、replay/recovery/policy 等。ActionSemantics 不应做同类 Runtime。

## 5. 竞品监控规则

每个 Sprint 开始时更新最近邻：

- 检查 GitHub Releases / commits / Issues / Roadmap。
- 把功能分为 `implemented`, `documented`, `planned`, `research-only`, `unknown`。
- 只有 `implemented` 并通过运行测试，才可写为已实现能力。
- 若竞品在 MVP 周期内实现完全相同的 protocol-lifecycle + commit-boundary + Oracle 流程，记录 ADR 并考虑与其集成/贡献，而不是继续堆同质功能。
