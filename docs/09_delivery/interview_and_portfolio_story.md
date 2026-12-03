# 作品集与面试展示叙事

## 1. 一句话介绍

ActionSemantics Lab 是一个协议版本感知的 MCP stateful-write lifecycle / commit-boundary 专项测试工作台（不是完整 MCP conformance certification）。它在受控环境中注入传输/取消/迟到提交故障，通过独立 Oracle 验证业务效果，并将 Agent 决策、MCP 请求与后端副作用关联成可重放的证据链。

## 2. 30 秒介绍

“我做 ActionSemantics 是因为 Tool-Using Agent 的失败不只表现为回答错误。工具请求超时的时候，下游支付/订单系统可能已经提交，也可能还在处理中。普通日志不能证明真实业务状态。我实现了一套 MCP 协议感知的故障测试平台，在请求流关闭、响应丢失和延迟提交时观测 MCP Server 的执行阶段，并用独立只读 Oracle 验证实际业务副作用。它可以复现重复退款、未知结果和幂等冲突，并导出回归测试。”

## 3. 3 分钟 Demo 顺序

1. 正常退款：Agent/Client 一次调用，Oracle 看到 1 个 effect。
2. Post-Commit Response Loss：业务效果已经提交，但客户端没有收到响应；展示 Outcome Unknown。
3. Late Commit + Read Lag：客户端查询未见后重试，后端出现两次 effect；Oracle 标记 Duplicate Effect。
4. 开启稳定业务幂等 Key：相同逻辑操作只产生 1 个 effect。
5. 同 Key 异参：Effect Payload Fingerprint 不同，服务端拒绝第二次执行。
6. 展示 MCP 2026-07-28 vs 2025-11-25 protocol profiles 的实际观测差异。
7. 导出 Replay/CI 报告，显示 Seed、版本、事件和 Oracle 证据。

## 4. 面试深挖题准备

- 为什么 JSON-RPC Request ID 不能作为 Idempotency Key？
- 为什么 Trace ID 不等于 Logical Action ID？
- 为什么 Post-Commit Response Loss 与 Late Commit 是不同故障？
- 为什么 SSE stream close 不等于业务事务回滚？
- 为什么 Proxy 无法控制任意第三方数据库的 commit phase？
- 为什么只读 read model 的 Not Found 不代表权威状态为失败？
- 同 Key 异参如何检测？哪些字段参与 Semantic Payload Fingerprint？
- 外部支付已成功、本地 Idempotency Ledger 尚未写入时如何处理？
- Oracle 怎样保持独立？如何避免 Agent 操纵评分数据？
- 如何区分 Agent 主动重试和 Proxy Duplicate Delivery？
- 何时必须返回 UNKNOWN？
- 为什么本产品不声称 Exactly-Once？
- CATT、Agent Effects Testkit、MCP Failure Lab 的能力边界是什么？你实际复现了哪些？

## 5. 简历用语（完成后才可使用）

建议：

“Built a protocol-aware MCP stateful-write lifecycle and commit-boundary testing workbench with deterministic fault scheduling, independent business-effect verification, semantic idempotency contracts, and cross-layer causal traces. Validated Streamable HTTP cancellation and commit-boundary scenarios using a synthetic payment backend; exported reproducible regression fixtures and CI reports.”

不要在未经验证前写：
- “guaranteed exactly-once execution”
- “first/only platform”
- “tested all MCP clients”
- “production-grade payment security”

数字必须来自自己保存的原始实验结果，不提前写成功率或吞吐量。
