# 市场问题与岗位匹配（定性分析，不是招聘统计）

## 1. 项目面向的工程问题

企业采用 Tool-Using Agent 后，Agent 不再只输出文本，而是能够修改订单、支付、库存、审批、工单和部署状态。此时需要同时处理：

- 模型决策的不确定性；
- 工具 Schema / 描述约定；
- MCP/HTTP/SSE 请求生命周期；
- 网络超时、取消和重试；
- 服务端异步任务和事务提交；
- 数据库幂等与并发；
- 结果可见性延迟；
- 真实效果与 Agent 最终声明的一致性。

ActionSemantics 以 MCP stateful-write path 为首个窄切入点。未来可以扩展到其他 Tool Calling 协议，但不把这一点作为 MVP 承诺。

## 2. 对口岗位族

以下是岗位技能映射，不是“岗位数量最多”或“通过率更高”的统计结论。

| 岗位族 | 可以展示的能力 | 相关代码/证据 |
|---|---|---|
| AI Application / Full-stack Engineer | LLM tool use、MCP、前后端、模型适配、用户体验 | Agent Adapter、Scenario Lab、Timeline、Reports |
| Agent Platform / AI Infrastructure Engineer | Tool runtime behavior、protocol、tracing、failure recovery | Proxy、Fault Scheduler、Protocol Matrix、Events |
| Backend / Distributed Systems Engineer | 幂等、事务、并发、超时、异步任务、读写一致性 | Payment Simulator、Idempotency、Late Commit、Oracle |
| QA Automation / Developer Productivity | 测试平台、回归、可复现、CI、证据产物 | Scenario Catalog、Replay、JUnit、GitHub Actions |
| Reliability / Platform Engineer | Fault injection、可观测性、安全边界、故障分析 | Runbook、Security Model、Timeline、Benchmark |

## 3. 面试叙事结构

推荐叙事不是“我做了一个 AI Agent”，而是：

> 我实现了一个协议版本感知的 MCP stateful-write profile-scoped protocol lifecycle behavior workbench。它通过确定性故障调度，在 Streamable HTTP 请求生命周期和服务端提交边界注入受控故障，再用独立只读 Oracle 验证业务效果，并通过 Action/Attempt/Request/Execution/Effect 证据链定位重复或未知副作用。

面试时展示：

1. 一个 Late Commit 失败案例；
2. 三泳道因果时间轴；
3. 同 Key 异参冲突测试；
4. 旧/新 MCP Protocol Profile 差异；
5. Proxy/Server/Backend 的故障责任边界；
6. 与 CATT / Agent Effects Testkit / MCP Failure Lab 的实际 parity 对照；
7. 限制：不保证 Exactly-Once，不控制任意第三方 DB commit，不把未知状态判为失败。

## 4. 作品是否达到旗舰标准的自检

如果只有 MCP Proxy + 几种 Timeout + Dashboard，不合格。

至少要有：
- 真实 MCP Client/Server 端到端路径；
- 两个协议 Profile 的有证据测试；
- Reference Business System 和独立 Oracle；
- 可控提交边界与延迟可见性；
- 版本化 Effect Contract 和 payload fingerprint；
- Action-to-Effect causal correlation；
- 固定 Seed Replay 和 CI；
- 公开 Benchmark 原始数据和限制；
- 可自托管完整应用和静态 Online Demo。
