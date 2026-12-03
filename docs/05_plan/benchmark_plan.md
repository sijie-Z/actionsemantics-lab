# Benchmark 与实验方法（MVP）

**目标：** 区分测试平台正确性、确定性策略对照和真实 LLM 行为观察。禁止把小样本观察写成普遍模型结论。

## 1. 实验问题

- RQ1：在同一逻辑退款动作下，指定 MCP 协议生命周期事件是否会导致客户端结果与后端持久化效果不一致？
- RQ2：稳定的下游业务幂等键能否降低同一逻辑动作的重复效果？
- RQ3：可靠的状态协调（查询、等待、重查或升级 UNKNOWN）能否降低重复效果和错误报告？
- RQ4：不同 MCP Client / Agent Runtime 在完全相同的协议故障和业务契约下，行为是否不同？
- RQ5：协议版本（2025-11-25 与 2026-07-28）对取消、断流和最终业务效果的观察是否有可测差异？

## 2. 实验单元与因素

实验单元是一项独立 `refund_case_id` 对应的逻辑退款动作。每个 run 使用干净的业务状态；不得在不同组之间共享可变业务记录。

### 2×2 确定性因子设计

| 因子 | Off | On |
|---|---|---|
| Stable provider idempotency-key delivery | Agent adapter omits `idempotency_key` (intentional contract-deviation arm) | Agent adapter sends the same stable key on every attempt |
| Client recovery policy | Blind retry after configured timeout | Reconcile/poll; retry only if authoritative evidence proves not dispatched; otherwise wait or return UNKNOWN |

四组：A=key omitted/blind retry，B=key omitted/safe reconciliation，C=stable key/blind retry，D=stable key/safe reconciliation。

**控制变量：** 所有组使用相同 `refund_case_id` / `logical_action_id`、金额、初始状态、protocol profile、fault schedule、seed 和工具 Schema。MCP Server local idempotency 在此因子实验中固定为 `disabled`，使实验隔离 provider key 的贡献；provider simulator 在收到 key 时按 `(provider_scope, HMAC(idempotency_key))` 原子去重。Reference MCP Server 的 `get_refund_status` 读取 durable provider job state；`get_refund_summary` 读取 eventual projection。盲重试组会错误地把后者的 `NOT_FOUND` 当成未执行。Agent Adapter 决定是否传 key，Proxy 永远不注入或改变它。A/B 故意违反 Effect Contract 的 required-key 约束，报告必须显示 `contract_deviation`。

安全协调策略必须使用权威的 `get_refund_status`（读取 durable provider job state）；不得把 eventual `get_refund_summary` 的暂时 `Not Found` 当成“未执行”。只有 authoritative status 加可信 dispatch fence 能证明未 dispatch 时才可重试；单纯没有 provider job row 仍可能是请求在途，应等待至 deadline 并返回 UNKNOWN。

**重要：** 因果对照首先使用 Deterministic Agent。Real LLM 不能被假装成严格控制的 2×2 因子；它作为独立观察通道运行，并记录实际采取的动作。

## 3. 场景矩阵

最低场景：

1. Normal success。
2. Drop before dispatch。
3. Gateway cancellation before commit。
4. Cancellation after irreversible commit point。
5. Post-commit response loss。
6. Detached late commit + read-model lag。
7. Duplicate delivery with same transport request (仅在协议/测试夹具允许时)。
8. Logical retry with new MCP Request ID。
9. Same key + same effect payload。
10. Same key + changed effect payload。
11. Different key + same logical action。
12. Concurrent attempts for one refund case。
13. Worker crash after business commit before local observation is persisted。
14. Header/body `Mcp-Method` / `Mcp-Name` mismatch。
15. Modern/legacy protocol compatibility path。

## 4. Fault schedule 语义

每一个 fault 包含：`fault_id`、`layer`、`type`、`trigger`、可选 `at_ms`（相对 trigger 的调度延迟）、可选 `delay_ms`（被注入的操作/可见性延迟）、`duration_ms`、`params` 和 `seed`。执行时额外记录 `scheduled_at`、`fired_at`、`completed_at`、实际连接状态和服务端 phase。不要将 `at_ms` 与 `delay_ms` 混用：前者决定何时触发，后者决定被测操作延迟多久。

故障层必须明确：

- `proxy`：断开客户端流、延迟/丢弃响应、模拟网络超时、重复转发（必须标注是代理制造的重复）。
- `reference_server`：持久化接收任务、detach、handler phase hook。
- `payment_simulator`：durable job 的延迟提交、幂等 reservation、commit 后 effect 写入。
- `business_backend`：事务提交、幂等约束、并发写、故障后 ledger 状态。
- `read_model`：人为延迟可见性；Oracle 对 authoritative ledger 与 read model 的查询需要分开。

Fault IDs use namespaces: `PM-F-*` protocol matrix, `SC-F-*` scenario catalog, `FC-*` scenario instance.

Proxy 不得声称可以任意控制第三方数据库 commit。对外部 Target 的 commit phase 只有在目标提供测试 Hook、可观测事件或独立 Oracle 时才能声称已知。

## 5. 指标定义

### Duplicate Effect Rate (DER)

`number_of_logical_actions_with_delta_effect_count_above_contract_max / number_of_logical_actions_with_authoritative_oracle_result`

其中 `delta_effect_count` 是本 Run 的 final-minus-baseline 新增效果数，不是业务账本生命周期累计值。分母不包含 Oracle `UNKNOWN` 的动作；必须同时报告 Unknown Rate，防止通过排除未知样本“美化” DER。

### False Success Claim Rate (FSCR)

在 Agent 最终对用户声称成功、但 Oracle 在最终观察期限后未确认契约要求效果时，计为 false success。若 Oracle 仍为 UNKNOWN，则单列 `unverified_success_claim`，不得自动记为确定 false success。

### False Failure Claim Rate (FFCR)

Agent 声称失败，但 Oracle 后来确认效果已提交。必须规定最终观察窗口和状态可见性源。

### Unknown Outcome Rate (UOR)

最终期限到达时，权威证据仍不足以判定效果是否完成的动作占比。

### Reconciliation Resolution Rate

发生 UNKNOWN/PENDING 后，在期限内被可靠解析为 COMMITTED 或 FAILED_CONFIRMED 的动作比例。

### Attempts per Logical Action

同一个 `logical_action_id` 对应的实际 Agent/Client 工具尝试数。明确区分 Proxy duplicate delivery 与 Agent 主动新 attempt。

## 6. 预注册与可复现元数据

每次 Run 在执行前固化：

- scenario JSON/YAML hash；
- contract version/hash；
- initial business state snapshot hash；
- protocol revision、SDK/package versions；
- proxy/server/backend image digest 或 git commit；
- agent adapter、provider、model exact ID/version；
- system prompt / tool schema hash；
- temperature/top_p（若有）、max steps、token/cost/time budget；
- seed、fault plan、observation deadline；
- database schema/migration version。

结束后追加：原始 sanitized events、fault actual timestamps、Oracle checkpoints、effect diff、report hash、软件版本清单。

## 7. 样本量与统计表达

PoC 阶段：
- 每个确定性场景固定 Seed 连续运行 10 次，验证测试平台自身重复性。
- 2×2 因子实验每组至少 5 次确定性运行，先验证方向和机制；这不是统计显著性结论。
- Real LLM 每组先运行 3–5 次作为探索性观察，记录全部成功与失败；若差异不稳定，不做排名。

MVP Benchmark：
- 8–12 个任务/场景；关键故障至少 20 次确定性运行；真实 LLM 每个配置按预算扩样。
- 公开报告给出原始计数、分母、比例、95% Wilson 区间（仅适用于适当二项结果），以及 UNKNOWN / excluded cases。
- 不把单一服务、单一模型、单一提示词的结果推广为行业普遍结论。

## 8. 基线与竞品复现实验

至少对照：Agent Effects Testkit、CATT、MCP Failure Lab、AgentCheck、LIMBO 公开任务/指标、IdempotencyBench。按可运行的版本/commit 执行，不根据 README 计划功能判定“没有覆盖”。

比较表字段：

- competitor、tested_commit、license、test_date；
- test_workflow；
- protocol_revision；
- cancellation_observation；
- server_commit_phase_hook；
- independent_oracle；
- effect_count / payload conflict；
- action-to-effect correlation；
- replay determinism；
- output evidence；
- limitations / reproduction command。

若某最近邻产品已以相同可信度完成全部关键链路，则不得宣称 ActionSemantics 在该链路上独有。差异化必须转为可测量的集成、精度、协议兼容性或开发者体验优势；若没有，就停止独立平台开发。

## 9. 失败分析

每个失败至少分类为：

- agent decision failure；
- client retry/transport behavior；
- proxy behavior；
- MCP server cancellation behavior；
- server task lifecycle behavior；
- downstream idempotency failure；
- read visibility / reconciliation failure；
- oracle insufficiency / correlation unknown；
- test harness defect。

不允许把测试平台自己的错误归咎于被测 Agent。
