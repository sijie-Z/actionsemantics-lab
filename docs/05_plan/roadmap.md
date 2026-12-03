# 完整开发路线图（单人 + AI Coding Agent）

## 时间估算说明

建议估算 **8–10 周的单人密集开发**（假设每周 25–35 小时有效工程时间，且使用 AI 辅助开发）。这不是交付承诺。每个阶段以 Gate 验收，不以日历自动判定完成。若 Gate 0/竞争差异化不成立，后续周数不应继续投入。

## Milestone Overview

| Milestone | 周期参考 | 主要交付 | Exit Gate |
|---|---|---|---|
| M0 Technical Spike | 2–3 天 | MCP SDK、双协议、SSE/cancel、最小透明 Proxy | Gate 0 |
| M1 Reference Sandbox | 第 1 周 | Refund/Payment simulator、Oracle、MCP Server | Gate 1 |
| M2 Protocol Proxy | 第 2 周 | HTTP/SSE Proxy、protocol profiles、header/body validation | Gate 2 |
| M3 Fault Engine | 第 3 周 | Fault Scheduler、四类 P0 故障、Late Commit | Gate 2 |
| M4 Contract + Correlation | 第 4–5 周 | Effect Contract、Contract Evaluator、IDs、事件 | Gate 3 + Gate 4 |
| M5 UI & Reports | 第 6–7 周 | 三核心视图、JSON/HTML/JUnit、Replay、Worker | Gate 5 |
| M6 CI & Hardening | 第 8 周 | Docker Compose、GitHub Actions、Security gates | Gate 6 |
| M7 Benchmark & Launch | 第 9–10 周 | 结果报告、只读 Demo、文档、release | Gate 7 |

> Gate 的权威定义在 `acceptance_gates.md` + `GATE_MAP.md`。本表只给周期参考；Real LLM lane 是 P1 观察项，不是 Exit Gate。

## 每周详细工作

### Week 1 — Reference Business System + Gate 0

**Epic:** EPIC-01
- MCP SDK v2 smoke test。
- 双协议 profile spike。
- Refund Sandbox + Payment Simulator。
- Oracle read-only role。
- 基础事件记录。

**交付：** API/CLI 能调用 `issue_refund`，Oracle 确认 1 笔效果。

**风险：** SDK cancellation API 与 Proxy disconnect propagation。

### Week 2 — Protocol-aware Proxy

**Epic:** EPIC-02
- HTTPX/ASGI proxy transport adapter。
- SSE streaming forward/backpressure。
- Header/Body cross-check。
- Client/upstream disconnect distinction。
- legacy/modern cancellation tests。

**交付：** 无故障透传和 cancel/disconnect protocol report。

### Week 3 — Fault Scheduler

**Epic:** EPIC-03
- deterministic clock / scheduler abstraction。
- before-forward, timeout, post-commit response loss。
- stable Seed + fault event。
- proxy-level vs service-level injection separation。

**交付：** 同 Seed 的故障可稳定重现。

### Week 4 — Effect Contract + Oracle

**Epic:** EPIC-04
- Contract JSON Schema/Pydantic。
- payload canonicalization。
- same-key same-payload / mismatch behavior。
- read-model lag and Unknown classification。
- Oracle snapshot and state diff。

**交付：** 退款合同能对重复效果/金额/币种/Unknown 做确定性判定。

### Week 5 — Agent Adapter + Correlation

**Epic:** EPIC-05
- Scripted Agent adapter（必须）。
- One Real LLM Agent adapter（P1 可选观察项，不是 Gate 条件）。
- logical action / attempt / MCP request / server execution / effect IDs。
- trace_id/span_id optional bridge。
- record agent final claim without using it as Oracle.

**交付：** 两个 Agent execution lane 能跑同一 Scenario。

### Week 6 — Three-Lane Timeline

**Epic:** EPIC-06
- event query API。
- event projection and timeline sort.
- explicit/contract/heuristic/unknown correlation display.
- late commit branch visualization。

**交付：** 可从一个 run 看到 Agent decision、MCP event、backend effect。

### Week 7 — Contract Lab + Reliability Matrix

**Epic:** EPIC-07
- YAML editor and validation.
- Scenario builder with fault timeline.
- 2×2 deterministic matrix.
- report compare, export JSON/HTML/JUnit。

**交付：** 无需看代码即可配置和解释核心测试。

### Week 8 — CI / Security / Packaging

**Epic:** EPIC-08
- Docker Compose profiles。
- GitHub Actions sample。
- security allowlist, redaction, read-only Oracle check.
- replay sandbox policy.
- end-to-end regression suite。

**交付：** clean checkout -> compose up -> run scenario -> report。

### Week 9–10 — Benchmark, Demo, Release

**Epic:** EPIC-09
- 8–12 scenario reference suite。
- repeat fixed seeds; small LLM experiment set.
- public read-only Replay dataset.
- docs, diagrams, tutorial video/GIF。
- release packaging and license review。

**交付：** GitHub-ready public MVP.

## 范围锁定规则

- 每个 Epic 先完成 P0，再考虑 P1；P1 不得被当作 Gate 证据直到完成。
- 一个 issue 一个 PR；PR 必须全绿（lint/unit/integration/protocol/e2e/security/contract + 机器人检查）才能 merge。
- 新功能必须回答：是否帮助测试协议生命周期与业务提交语义一致性？
- 新依赖必须有 ADR，并说明为什么不能复用现有组件。
- 新的 Agent Framework 不能在 M5 之前加入。
- 不新增支付供应商，不新增多业务域，除非退款流程已经全量验收。

## 时间权重建议

| 工作 | 精力比例 |
|---|---:|
| MCP Proxy / protocol lifecycle / Fault Scheduler | 25% |
| Reference Server / Business Backend / Oracle | 25% |
| Effect Contract / ID Correlation / Trace | 20% |
| Agent lanes / Benchmark | 10% |
| UI / Reports / Demo | 15% |
| Packaging / docs / security | 5% |

此比例是初始规划，若 UI 进度不足应优先砍非关键交互，不可砍 Oracle/测试正确性。
