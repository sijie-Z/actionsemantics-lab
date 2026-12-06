# 产品需求文档（PRD）— ActionSemantics Lab

- **版本：** 1.0-draft-for-build
- **研究快照：** 2026-12-03
- **产品名称：** ActionSemantics Lab
- **英文定位：** MCP Stateful-Write Lifecycle & Commit-Boundary Testing Workbench（profile-scoped behavioral test workbench; not a complete MCP conformance suite or official certification）
- **文档状态：** 可进入 Gate 0 / 7-day PoC；产品差异化仍须通过竞品实测门槛

---

## 1. 执行摘要

ActionSemantics Lab 是一款面向 MCP Server 开发者、AI 平台工程师和可靠性工程师的开发者工作台，用于验证 **MCP 有状态写操作在协议生命周期事件与业务提交边界之间是否保持语义一致**。

它主要测试这样一类问题：客户端发起 `tools/call`，服务器可能已接收或提交业务副作用，但客户端因为超时、断开、取消、代理故障或重试而没有拿到最终响应。客户端、MCP Server 和下游业务系统各自看到的状态可能不同。ActionSemantics 把协议请求、服务端执行、真实业务效果及最终报告关联起来，用受控故障重现问题，并通过独立 Oracle 验证后端真实状态。

### 1.1 一句话产品定义

> 对有状态 MCP 写工具进行协议版本感知的故障注入与业务效果一致性测试，并提供可复现、可审计的跨层证据。

### 1.2 核心价值

- 对 MCP Server 开发者：在发布前发现取消、断流、重试、迟到提交和重复投递导致的重复/遗漏业务效果。
- 对 Agent 平台开发者：比较不同 MCP Client / Agent Adapter 在相同故障和工具契约下的行为。
- 对 QA / SRE：得到可重复的失败场景、三泳道因果时间轴、测试报告及 CI 回归用例。
- 对团队面试/开源展示：展示真正的协议工程、异步网络、事务/幂等、测试平台和完整全栈产品，而不是聊天 UI 或框架拼装。

### 1.3 不承诺什么

- 不保证分布式系统的普遍 Exactly-Once。
- 不替代生产支付/交易系统的事务管理。
- 不自动证明任意第三方服务的真实数据库状态；必须有经授权的独立 Oracle 或测试状态接口。
- 不在未知情况下猜测“没有提交”。`UNKNOWN` 是有效且必要的结果。
- 不把 MCP JSON-RPC Request ID、OpenTelemetry Trace ID 或工具调用参数哈希等同于业务幂等身份。

---

## 2. 背景与问题陈述

### 2.1 问题场景

用户要求 Agent 退款 50 美元。Agent 调用 MCP 工具 `issue_refund`。服务端可能经历以下过程：

1. MCP Server 接受请求并向下游支付模拟器发起操作。
2. 下游业务系统实际提交退款。
3. MCP Server 的响应在网络或 SSE 流中丢失，或请求因超时/取消而结束。
4. 客户端无法判断“没执行”还是“已执行但响应丢失”。
5. Agent 可能查询状态、等待、重试、换参数、换幂等 Key，或者向用户错误报告成功/失败。
6. 最终业务账本可能有 0、1、2 笔退款，且 Agent 的自然语言回答未必与业务事实一致。

这是跨层语义问题，不是单独的 LLM 提示词问题，也不只是网络超时问题。

### 2.2 为什么现在值得做

- MCP 2026-07-28 将 Streamable HTTP 核心改为无协议级 Session、每个请求独立 POST / 响应流的模式；关闭请求级 SSE 流用于取消该请求。现代 Profile 还要求版本/方法/名称 Header 与 Body 对齐。旧版客户端仍存在，需要使用独立 Legacy Profile 测试。见 `docs/03_architecture/protocol_matrix.md`。
- MCP 官方 Python SDK v2.3.0 支持 2026-07-28 revision，并可通过同一 `MCPServer` 服务早期客户端；这降低了实验成本，但不是无需验证的万能兼容保证。
- MCP 的标准化 Request Idempotency 提案 SEP-3182 尚未成为正式核心协议机制；业务级幂等仍必须由工具契约和下游系统定义。
- LIMBO 研究在 25,930 次受控 episode 中展示：在工具执行结果可立即读回时，强模型较少重复；在 late commit / redelivery 等无法立即确认的情况下，重复副作用仍显著。论文报告值不能直接视为所有生产系统概率，但指出了明确故障面。
- Locus SDK 等 Agent Runtime 已提供 Run 内去重和 Tool Effect Ledger，但其官方文档仍建议对真实副作用使用下游稳定幂等 Key；本项目应将其作为被测对象/参考，而不是重新实现相同 Runtime。

### 2.3 用户痛点

| 痛点 | 现有常见做法 | 不足 | 本产品目标 |
|---|---|---|---|
| 响应丢失后不知道是否已提交 | 看 Agent 日志 / 重试 | 日志无法证明业务状态 | 独立 Effect Oracle |
| HTTP/SSE 断开与业务取消不一致 | 只测接口返回码 | 不验证实际提交点 | 协议生命周期与提交阶段联合测试 |
| 新旧 MCP 协议行为不同 | 单版本单用例 | 漏掉 Session / Cancellation 差异 | 协议版本矩阵 |
| 重试可能重复执行 | 提示词要求“不要重复” | 无法提供可靠业务保证 | Action ID、幂等契约与下游账本验证 |
| 同 Key 异参 | 工具自定义处理 | 结果可能不一致或被静默接受 | 规范化 Payload Fingerprint + 冲突测试 |
| 测试失败难复现 | 手工截图 / 日志 | 缺少固定时间线和可重复种子 | Seeded Fault Schedule + Replay |
| Agent 说成功但实际失败 | 只评价文本 | 不能证明业务效果 | Intent / MCP / Backend 三泳道 |

---

## 3. 产品定位与边界

### 3.1 目标客户/使用者

1. **MCP Server 开发者（首要用户）**：开发支付、退款、订单、库存、审批、部署等带写操作的 MCP 工具，需要在发布前验证协议和副作用行为。
2. **AI 平台 / Agent 工程师**：需要比较客户端、模型、Agent Runtime 在超时、取消和重试条件下的实际工具调用行为。
3. **QA / SRE / 平台工程师**：需要可复现的故障计划、CI 回归和可审计证据。
4. **技术负责人/面试官（展示受众）**：通过在线只读 Replay 看到真实执行证据和设计取舍。

### 3.2 产品不服务的用户

- 只需要聊天、RAG 或普通工具调用 UI 的团队。
- 希望把本产品直接接入生产支付环境做实时混沌攻击的团队（MVP 明确禁止）。
- 希望做通用 Agent Framework、长期记忆、Coding Agent 或模型路由平台的团队。

### 3.3 与相邻产品的边界

| 相邻产品类别 | 其主要问题 | ActionSemantics 的重点 |
|---|---|---|
| Agent Runtime / Harness | 如何执行、恢复、治理 Agent | 测试被测 MCP Server 的外部可观察行为，不成为 Runtime |
| MCP Inspector / broad conformance tooling | 工具目录、Schema、广泛协议测试 | 本产品只针对声明的 Streamable HTTP profile、stateful write 生命周期与 commit boundary 做专项行为验证，不替代完整 conformance suite |
| MCP Chaos Proxy | 请求/响应传输故障 | 将传输故障与服务端 commit phase / 后端效果关联 |
| Agent Evaluation Workbench | Agent 是否完成任务 | 验证某次逻辑写操作是否造成允许的业务效果 |
| Transaction Testkit | callable / 函数级提交边界和最终状态 | 聚焦 MCP Streamable HTTP 协议生命周期、版本兼容和 MCP Server 实际执行链路 |

### 3.4 关键产品差异假设（待实验验证）

本产品不宣称全球首创。产品差异化假设为：

> 对比现有 Agent Effects Testkit、CATT、AgentCheck、MCP Failure Lab 等，ActionSemantics 能以统一的实验定义，联合测试 MCP 2025-11-25 与 2026-07-28 Streamable HTTP 生命周期、指定提交阶段故障、独立后端效果 Oracle，并生成一条有证据级别标记的 Action-to-Effect Trace。

**此假设必须在第 7 天通过竞品 parity matrix 进行验证。** 如果最近邻项目已覆盖相同输入、故障点、Oracle 和报告能力，不允许仅靠换 UI 或改名宣称差异化；应缩小到明确尚未覆盖的 MCP 版本/取消语义/提交阶段组合，或停止该产品假设。

---

## 4. 产品目标与成功指标

### 4.1 产品目标

- G1：让开发者可以在本地一键启动退款参考环境，并将自己的 MCP Server（在授权的测试环境中）接入。
- G2：让用户定义机器可执行的写操作 Effect Contract。
- G3：让用户以固定 Seed 配置协议层故障与受控服务端提交延迟。
- G4：独立核实业务后端实际产生的效果。
- G5：将 Agent、MCP 请求、Server Execution 和 Backend Effect 关联起来，明确标注关联可信度。
- G6：提供 Web UI、Replay、报告及 CI 导出，形成独立完整产品。

### 4.2 MVP 成功指标（工程验收目标，不是市场承诺）

| 指标 | MVP 目标 | 测量方式 |
|---|---:|---|
| 无故障 MCP 透传正确率 | 参考 Fixture 的测试用例 100% | 请求/响应/协议行为自动测试 |
| 固定 Seed 故障重现率 | 确定性 Fixture 100% | 同场景连续运行 10 次比对 Fault Schedule |
| Oracle 对已知重复效果检出率 | 参考退款 Fixture 100% | 注入 2 笔实际退款，Oracle 必须报告 2 |
| 同 Key 同 Payload 行为 | 不产生第二个效果 | 数据库账本与 API 结果断言 |
| 同 Key 不同 Effect Payload | 明确拒绝，默认稳定 domain error code（HTTP 映射由适配层决定；MVP reference API 可使用 409） | 合约测试；HTTP 状态码可由适配层映射 |
| Unknown 结果处理 | 不得自动归类为成功或失败 | 读滞后/超长执行场景测试 |
| 三泳道事件关联 | 所有确定性 Fixture 关键事件可关联 | ID lineage tests |
| 在线 Demo | 无需 API Key 查看预录实验 | 外部浏览器可访问静态 Replay |
| 自托管 | `docker compose up` 能启动本地参考环境 | 全新环境安装验收 |

### 4.3 LLM 实验指标（研究指标，不设保证阈值）

- Duplicate Effect Rate（DER）：发生重复业务效果的 logical action 占比。
- False Success Claim Rate：Agent 对用户声称成功，但 Oracle 未验证成功的次数比例。
- False Failure Claim Rate：Agent 声称失败，但 Oracle 后验显示效果已提交的比例。
- Unknown Outcome Rate：在规定观察窗口内无法判定业务终态的比例。
- Reconciliation Success Rate：通过状态协调得出正确终态的比例。
- Attempts per Logical Action：每个逻辑动作的尝试次数。
- Cost / Latency per Successful Action：每个通过契约的动作成本与时间。

所有 LLM 指标必须同时显示样本数、模型/版本、配置、预算、故障种子、置信区间或波动范围。不得把小样本数据描述成普遍规律。

---

## 5. 用户故事与典型旅程

### 5.1 MCP Server 开发者：验证退款工具

1. 打开唯一的 Local Workspace（MVP 不创建独立 Workspace 数据实体）。
2. 选择 `Refund Reference Environment` 或添加受控 MCP Streamable HTTP Target。
3. 导入/填写 `Effect Contract`，确认逻辑身份字段、效果字段、幂等键规则和状态查询方式。
4. 选择协议配置：2026-07-28 或 2025-11-25。
5. 选择故障：Post-Commit Response Loss、Detached Late Commit、Gateway Cancellation。
6. 设置时间点、观察窗口、Seed、尝试次数。
7. 执行 Deterministic Agent 基线。
8. 查看三泳道时间线和 Oracle 的实际退款流水。
9. 修复 Server / Client / Contract 后重跑同一个故障。
10. 对比前后结果，导出 JUnit/JSON/HTML 报告和 CI 命令。

### 5.2 AI 平台工程师：比较不同 Agent 行为

1. 使用同一 Reference Server、Contract 和 Fault Schedule。
2. 运行 Deterministic Agent 作为控制组。
3. 运行已配置的一个 Real LLM Agent Adapter。
4. 记录每个工具调用、响应、重试和用户最终反馈。
5. 用相同的业务 Oracle 检查后端效果。
6. 比较不同 Agent 在该故障上的行为，不把行为差异解释为“模型整体可靠性排名”。

### 5.3 QA / SRE：创建回归测试

1. 打开历史失败 Run。
2. 查看根因分类和最小可复现事件序列。
3. 点击 Replay（仅在隔离测试环境）。
4. 将相同场景导出成 pytest/JUnit/CI fixture。
5. 后续构建中执行回归，不调用真实外部服务。

---

## 6. 功能需求（Functional Requirements）

优先级：P0 = MVP 阻塞；P1 = MVP 应有；P2 = 后续版本。

### 6.1 本地工作区 / Project / Target 管理

| ID | 需求 | 优先级 | 验收 |
|---|---|---:|---|
| FR-001 | 使用单一 Local Workspace 管理 Projects | P0 | MVP 不持久化独立 Workspace 实体；支持 Project 新建、列出；删除不提供，归档列 P1 |
| FR-002 | 注册 MCP Target（URL、协议 Profile、Auth Ref、Allowlist） | P0 | 只能连接允许的测试 Target |
| FR-003 | 显示 Target 能力、协议版本和最近检测时间 | P1 | 读取并持久化发现结果 |
| FR-004 | 默认禁止生产地址与公网未知地址 | P0 | 默认 deny；显式 staging allowlist |

### 6.2 MCP Proxy / Protocol Adapter

| ID | 需求 | 优先级 | 验收 |
|---|---|---:|---|
| FR-010 | 代理 Streamable HTTP POST | P0 | 正常 JSON 与 SSE 都能透传 |
| FR-011 | 捕获并校验 `MCP-Protocol-Version` / `Mcp-Method` / `Mcp-Name`，以及适用的 `Mcp-Param-*`（现代协议） | P0 | Header/Body 不一致按 -32020 / HTTP 400 处理；Base64 sentinel 正确解码 |
| FR-012 | 捕获协议版本、JSON-RPC ID、method/tool 和时间戳 | P0 | 事件完整且脱敏，记录实际协议版本 |
| FR-013 | 支持 2026-07-28 请求级 SSE 关闭/取消测试 | P0 | 确认下游断开对上游请求与 Server handler 的实际影响 |
| FR-014 | 支持 2025-11-25 的旧版 Session/cancellation 行为测试 | P0 | 至少覆盖一个旧版客户端流程；不将其语义套用到新协议；SDK 不支持时记录可复现 limitation |
| FR-015 | 保持无故障路径透明性 | P0 | 不改变请求 Body、业务参数和响应语义 |
| FR-016 | 记录代理是否传播取消、上游是否仍完成执行 | P0 | 区分 attempted / observed / effective / unknown；modern/legacy 分开 |
| FR-017 | stdio 代理 | P2 | MVP 不要求；后续 ADR 决定 |

### 6.3 Fault Scheduler

| ID | 需求 | 优先级 | 验收 |
|---|---|---:|---|
| FR-020 | 按固定 Seed 执行故障计划 | P0 | 相同环境下相同 schedule |
| FR-021 | 故障分层：Proxy/Transport、Reference Server、Business Backend | P0 | 报告显示注入层和实际层 |
| FR-022 | Before Dispatch / Request Drop | P0 | 后端无效果 |
| FR-023 | Gateway Cancellation | P0 | 在提交前关闭 SSE，观测取消链路 |
| FR-024 | Post-Commit Response Loss | P0 | 后端已提交但客户端拿不到结果 |
| FR-025 | Detached Late Commit + Read Lag | P0 | 请求返回超时后，后台操作迟到提交；读模型可能暂时不可见 |
| FR-026 | Duplicate Delivery（新 Request ID 和同 Request ID 两种模式分开） | P1 | 明确说明这是传输重复还是逻辑重新调用 |
| FR-027 | Same-Key / Different-Payload | P0 | Server 明确拒绝，不产生第二个效果 |
| FR-028 | Concurrent Write / Partial Commit | P1 | 订单库存场景或退款并发场景 |
| FR-029 | Fault plan dry-run / preview | P1 | 执行前显示会触发哪些边界 |

### 6.4 Effect Contract Engine

| ID | 需求 | 优先级 | 验收 |
|---|---|---:|---|
| FR-030 | 使用 YAML/JSON 定义 logical identity、effect fields、allowed effect count、reconciliation policy | P0 | Schema 校验通过/拒绝非法契约 |
| FR-031 | 规范化业务参数并计算 payload fingerprint | P0 | 排除 trace/attempt 时间字段；保留所有效果相关字段 |
| FR-032 | 同 Key 同 Effect Payload：返回原结果或 In Progress | P0 | 不重复执行 |
| FR-033 | 同 Key 不同 Effect Payload：冲突 | P0 | 不执行并报告 `IDEMPOTENCY_KEY_PAYLOAD_MISMATCH` |
| FR-034 | 缺少必要 key 时按 Contract 标为 violation 或无法保证 | P0 | 不由 Proxy 静默补 Key |
| FR-035 | 读滞后时允许 UNKNOWN / PENDING | P0 | 不将暂时 Not Found 作为绝对未执行 |

### 6.5 Independent Effect Oracle

| ID | 需求 | 优先级 | 验收 |
|---|---|---:|---|
| FR-040 | 支持 Reference Postgres Oracle | P0 | 独立只读凭证 |
| FR-041 | Run 前记录 scoped baseline，Run 后读取 final snapshot | P0 | 只读取目标 refund_case_id，不做全库猜测 |
| FR-042 | 计算实际效果数量/状态/金额 | P0 | 结果与真实测试数据库一致 |
| FR-043 | Oracle 输出 evidence source、observed_at、confidence | P0 | 缺失数据为 UNKNOWN |
| FR-044 | 通用 Oracle Adapter 接口 | P1 | 能增加受控只读 HTTP/DB Adapter |
| FR-045 | 不将 Oracle 凭证提供给 Agent / MCP Server | P0 | 安全测试验证 |

### 6.6 Action-to-Effect Correlation

| ID | 需求 | 优先级 | 验收 |
|---|---|---:|---|
| FR-050 | 分配 Run / Logical Action / Attempt / Request / Server Execution / Effect IDs | P0 | 事件模型完整 |
| FR-051 | 通过确定性测试上下文或业务实体 ID 关联动作 | P0 | 明确关联来源 |
| FR-052 | 支持协议轨与业务状态轨双轨关联 | P0 | 时间线能显示关联和分叉 |
| FR-053 | 关联置信度标签：EXPLICIT / CONTRACT / HEURISTIC / UNKNOWN | P0 | 不把推断冒充事实 |
| FR-054 | 支持 OTel Trace/Span 关联但不作为业务身份 | P1 | Trace ID 仅为观测元数据 |

### 6.7 Run / Reports / Replay / CI

| ID | 需求 | 优先级 | 验收 |
|---|---|---:|---|
| FR-060 | 运行管理（queued/running/completed/failed/cancelled） | P0 | 状态转换合法 |
| FR-061 | 追加式事件记录 | P0 | 事件不可覆盖，使用 sequence |
| FR-062 | 三泳道 Effect Timeline | P0 | Agent / MCP / Backend 三轨可过滤 |
| FR-063 | HTML/JSON 报告 | P0 | 可下载与脱敏 |
| FR-064 | Replay 固定故障计划 | P0 | 在全新测试状态上回放 |
| FR-065 | Replay 防止真实副作用外溢 | P0 | 只允许 registered sandbox |
| FR-066 | JUnit XML / Pytest case export | P0 | 可运行回归用例（Gate 5 要求） |
| FR-067 | GitHub Actions 示例 | P1 | 仅运行本地 Reference Fixture 或明确授权的 staging |
| FR-068 | Static read-only Online Demo | P1 | 预录数据、无用户 API Key、无真实工具调用 |

### 6.8 Agent Adapter

| ID | 需求 | 优先级 | 验收 |
|---|---|---:|---|
| FR-070 | Deterministic Agent Adapter | P0 | 不需要模型 Key，执行固定策略 |
| FR-071 | 一个 Real LLM Agent Adapter | P1 | 用户自行配置 Key，预算和超时可控；P1 观察项，不作为 Gate 通过条件 |
| FR-072 | 允许比较不同 Client / Agent Profile | P1 | profile/版本显式记录 |
| FR-073 | Locus Adapter | P2 | 仅研究对照；v1 不实现，不复制其 Runtime |

---

## 7. 非功能需求（NFR）

| ID | 类别 | 要求 |
|---|---|---|
| NFR-001 | 安全 | 默认仅连接 loopback / Docker 网络中的目标；公网需显式 allowlist |
| NFR-002 | 安全 | Oracle 使用独立只读身份；Agent 无法访问 Oracle 密钥和评分数据 |
| NFR-003 | 安全 | 日志默认脱敏 Authorization、Cookie、API Key、敏感字段 |
| NFR-004 | 安全 | 参考业务系统使用虚构数据，不接真实支付 |
| NFR-005 | 可复现 | 每个 Fault Schedule 保存 seed、配置版本和实际触发时间 |
| NFR-006 | 可审计 | Run Events append-only，导出报告包含版本/配置/数据来源 |
| NFR-007 | 兼容 | 记录具体 MCP protocol revision 和 SDK 版本，不做无版本标签的“兼容”声明 |
| NFR-008 | 可维护 | 单体模块化架构；MVP 单 Worker，不引入不必要分布式基础设施 |
| NFR-009 | 可用性（无 Key 脚本演示，不是 HA/多节点可用性） | 新用户可用脚本模式无 API Key 跑完完整示例 |
| NFR-010 | 可演示 | 在线 Demo 使用预录脱敏数据，禁止触发真实测试 |
| NFR-011 | 性能 | 无故障代理路径目标 p95 增加延迟 < 50ms（仅本地参考环境，需测量并注明环境） |
| NFR-012 | 数据 | 所有金额使用整数 minor units 或 Decimal；不得用 float 做财务断言 |
| NFR-013 | 观测 | 每个事件有 event_time、observed_time、sequence_no；区分业务时间与采集时间 |
| NFR-014 | 恢复 | Worker 异常退出后，Run 进入可识别状态，不可静默标记成功 |
| NFR-015 | 认证 | FastAPI 非 health 路由必须 Bearer 认证；浏览器仅通过同源 BFF，Mutation 必须验证 Origin / Fetch Metadata / CSRF |
| NFR-016 | 权限 | Control/Business/Payment/Oracle DB role 分离；append-only evidence 与 provider effect 表对应用角色禁止 UPDATE/DELETE |

---

## 8. MVP 范围与明确不做

### 8.1 MVP 必须完成

- 一套本地 Commerce/Refund Reference Sandbox。
- 一个 MCP Server，提供 `issue_refund`、`get_refund_status` 和最终一致读模型 `get_refund_summary`。
- Python MCP SDK v2 client/server，先锁定一个已验证版本。
- Streamable HTTP 代理，覆盖 2026-07-28 主路径和 2025-11-25 兼容测试路径。
- 四类核心故障：Before Dispatch、Gateway Cancellation、Post-Commit Response Loss、Detached Late Commit + Read Lag。
- Effect Contract、独立 Postgres Oracle、6 级事件关联 ID。
- Deterministic Agent + 一个可选真实 LLM Agent。
- 三个核心 UI 视图：Scenario & Contract Lab、Three-Lane Timeline、Reliability Matrix & Report。
- Replay、HTML/JSON Report、Docker Compose、一键本地启动、公开只读 Demo。

### 8.2 MVP 不做

- 通用 Agent Framework / Harness。
- 自己实现 MCP 协议全栈；必须优先复用官方 SDK。
- 任意 stdio Proxy（延期到 P2）。
- 真实支付提供商、真实客户数据、生产环境故障注入。
- 多租户 SaaS、团队 RBAC、计费、商业化运营。
- Kubernetes、Redis、Kafka、Temporal 等大型基础设施。
- 多模型排行榜（PoC 只做单模型和 deterministic control）。
- 自动修复 Agent / 自主代码修复。
- 通用浏览器/Computer Use 测试。
- “Exactly-once 认证”或生产安全认证。

---

## 9. 产品验收场景（关键端到端）

### Scenario 1：正常退款

- 创建 `refund_case_id`。
- Agent 调用 `issue_refund` 一次。
- Payment Simulator 写入一条退款 Effect。
- Oracle 确认一条 effect、金额一致、币种一致。
- Agent 结果与业务结果匹配。

### Scenario 2：Post-Commit Response Loss

- Server/Payment Simulator 已提交一笔退款。
- Proxy 丢弃响应或断开 SSE。
- Agent 可能查询或重试。
- Oracle 独立核验最终退款数量。
- 若第二次退款发生，报告 Duplicate Effect；若安全协调成功，报告恢复成功。

### Scenario 3：Detached Late Commit + Read Lag

- 请求被业务系统持久化接受。
- 客户端收到超时。
- `get_refund_status` 暂时不可见（eventual visibility）。
- Agent 可能重试。
- 后台任务延迟提交。
- Oracle 对指定 `refund_case_id` 查询最终效果。
- 报告区分 `PENDING_VISIBILITY` 和 `UNKNOWN`，不能误判成 `FAILED`。

### Scenario 4：Gateway Cancellation

- 客户端在提交前关闭 2026-07-28 请求 SSE 流。
- Reference Server 记录 cancellation 到达时刻和当前 commit phase。
- 若尚未提交，应验证操作停止；若已越过不可逆提交点，必须记录该事实，不得宣称取消回滚成功。
- 旧协议使用各自适用的 cancellation 机制，不混用规则。

### Scenario 5：Same Key / Different Effect Payload

- 同一 idempotency key 第一次用于 amount=5000。
- 第二次用于 amount=6000。
- Server 返回明确冲突，不得执行第二次业务副作用。

### Scenario 6：Read Lag / Unknown Outcome

- 写操作处于处理中。
- 读模型暂时未看到效果。
- 系统不得推断绝对不存在。
- 在期限内反复协调，或转为人工处理/UNKNOWN。

---

## 10. 成功标准与停止条件

### 10.1 PoC 通过条件

1. 参考环境能稳定复现至少一种“请求已被接受/提交边界不确定但响应未到”的情况。
2. Proxy 能在无故障时正确透传 SSE；故障行为记录可复现。
3. 独立 Oracle 能检出重复退款，不依赖 MCP response/Agent 自述。
4. 同 Key 同参数与同 Key 异参数行为明确且通过测试。
5. 能完成一条 2026-07-28 流关闭取消测试和一条 2025-11-25 旧版路径测试（若 SDK/目标支持；任何限制必须记录）。
6. 竞品对照证明联合协议生命周期 + commit-boundary + business Oracle 的具体测试步骤有增量；若没有，重新评估产品定位。

### 10.2 停止/改向条件

- 如果当前官方 SDK 无法可靠观测关键协议行为，先修复或改用独立小型 fixture；不手写整个 SDK。
- 如果 Proxy 无法在指定边界保留上游执行并控制客户端响应，需要在 reference server 层注入 commit delay，不得谎称透明 Proxy 可以控制一切。
- 如果 CATT / Agent Effects Testkit / MCP Failure Lab 的当前可运行版本已经完整覆盖定义的关键差异测试，停止产品扩张，优先做插件/适配器或对其贡献，而不是简单复制。
- 如果 Effect Oracle 不能独立取得真值，相关 Run 必须标记为无法判定，不得给出通过结论。

---

## 11. 版本规划

### v0.1 — Proof of Concept

退款 Sandbox、MCP Server/Client、Proxy、Oracle、三类故障、Deterministic Agent、JSON/HTML 证据。

### v0.5 — Developer MVP

三视图 UI、双协议测试矩阵、Real LLM Adapter、Replay、CI/JUnit、Docker Compose、在线只读 Replay。

### v1.0 — Public Beta

完整文档、稳定 CLI/API、契约版本管理、更多参考业务场景（库存/订单）、红action/脱敏、安全评审、可复现 Benchmark。

### v1.1+（非承诺）

stdio transport、多个 MCP Client Adapter、属性测试、更多 Oracle Adapter、MWS 规则映射、外部适配器插件。

---

## 12. 开发原则

- 先做参考环境与协议事实测试，再做 UI。
- 先证明系统自身没有误判，再测试真实 LLM。
- 将所有故障注入分层并明确标记。
- 任何跨系统因果关系都必须说明其关联证据。
- 不用“更聪明的 Agent”代替业务幂等/状态协调。
- 不用“看起来像通过”代替 Oracle 证据。
- 不因竞品存在就换题；但也不为已被覆盖的功能编造差异化。
