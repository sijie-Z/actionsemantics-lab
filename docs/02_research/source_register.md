# 资料来源登记表

**核查日期：2026-12-03。** 下列资料用于 PRD/架构判断。动态项目在未来可能变化。访问时优先采用官方规范、官方 SDK 文档、论文正文/摘要和项目源代码；README 的自述数字需要标注为项目自报。

## A. MCP 官方协议与 SDK

1. MCP 2026-07-28 specification announcement: https://blog.modelcontextprotocol.io/posts/2026-07-28/  
   用途：确认 2026-07-28 稳定规范、stateless protocol core、MRTR、header-based routing、SDK 更新。
2. Streamable HTTP spec 2026-07-28: https://github.com/modelcontextprotocol/modelcontextprotocol/blob/main/docs/specification/2026-07-28/basic/transports/streamable-http.mdx  
   用途：POST request、SSE response stream、GET/Session/Last-Event-ID 变化、Origin 安全、请求流关闭和取消规则。
3. MCP Python SDK releases: https://github.com/modelcontextprotocol/python-sdk/releases  
   用途：v2.3.0 stable release、支持 2026-07-28、兼容旧版、FastMCP→MCPServer、Client API。
4. Python SDK v2 What’s New: https://github.com/modelcontextprotocol/python-sdk/blob/main/docs/whats-new.md  
   用途：协议版本行为、server/discover、旧版客户端路径、现代 HTTP 无 session、旧版仍需兼容。
5. Python SDK protocol versions: https://github.com/modelcontextprotocol/python-sdk/blob/main/docs/protocol-versions.md  
   用途：Client 自动协商、legacy/modern path。
6. MCP SEP-3182 Request Idempotency: https://github.com/modelcontextprotocol/modelcontextprotocol/pull/3182  
   用途：确认提案的动机和 proposed field；研究日期仍未作为正式核心机制发布。
7. MCP 2026-07-28 changelog/release: https://github.com/modelcontextprotocol/modelcontextprotocol/releases  
   用途：确认规范版本发布时间和状态。

## B. 关键论文与基准

8. LIMBO — Where Does Exactly-Once Live? (2026-09): https://arxiv.org/abs/2609.29095  
   用途：late commit、redelivery、readback、tool contract、idempotency key 研究；25,930 episodes 为论文报告值。
9. Idempotency Is Not Recovery (2026-11): https://arxiv.org/abs/2611.23353  
   用途：durable ledger、idempotency、post-crash reconciliation 的区别。
10. Cordon: Semantic Transactions: https://arxiv.org/abs/2606.17573  
    用途：多步骤 Agent 任务的语义事务概念；属于研究路线，非本产品实现蓝图。
11. AgentCheck (EMNLP 2026 System Demonstrations): https://aclanthology.org/2026.emnlp-demos.64/  
    用途：MCP tool response intervention、12 fault types、reproduce-intervene-mitigate、agent comparison。
12. CRM-Agent-Bench: https://github.com/salesforce-misc/crm-agent-bench  
    用途：有状态企业任务的 action/argument/order/response/target/protected state contract。
13. IdempotencyBench: https://github.com/gssanjana4/idempotencybench  
    用途：重复副作用指标和 ground-truth effect ledger 的参考。
14. ConsequenceBench: https://github.com/yuvin-labs/consequencebench  
    用途：独立 readback 和外部系统最终状态评测；当前项目自标记为 Development Preview / not qualified。

## C. 直接竞品/相关实现

15. Agent Effects Testkit: https://github.com/eschmidt01/agent-effects-testkit  
    用途：commit-boundary fault、state contracts、failure reduction、static report。README 自称 Alpha，并列出当前不支持的 integrations/features。
16. CATT: https://github.com/Coverage-Cat/consumer-agent-testing-tool  
    用途：MCP/app/browser/API consumer-agent surrogate testing、scripted/model-driven driver、service-side outcome checks、evidence、build compare。
17. CATT spec v0.3: https://github.com/Coverage-Cat/consumer-agent-testing-tool/blob/main/docs/spec-v0.3.md  
    用途：测试 lane、MCP profile、business outcome check、后续 commit/timeout 场景路线。区分已实现与计划。
18. MCP Failure Lab: https://github.com/anilloutombam/mcp-failure-lab  
    用途：MCP protocol/transport failure testing。
19. MCP Failure Observatory: https://observatory.mcplab.dev/  
    用途：公开测试观察和实现索引；数据为项目自身统计。
20. Oracle Locus idempotency docs: https://github.com/oracle/locus/blob/main/docs/concepts/idempotency.md  
    用途：Run 内 dedupe、tool effect ledger、checkpoint/replay、下游稳定 idempotency key 边界。
21. AgentLedger: https://github.com/yaogdu/AgentLedger  
    用途：Agent Runtime reliability layer 的直接竞品。
22. CONTINUUM: https://github.com/Under-Research-Labs/CONTINUUM  
    用途：语义 checkpoint、动作账本和恢复机制的直接竞品。
23. Agent Chaos: https://github.com/reaatech/agent-chaos  
    用途：Agent/tool/provider fault injection。
24. Proctor: https://github.com/dylanp12/proctor  
    用途：benchmark sandbox / hidden test protection 参考。

## D. 工程文档

25. PostgreSQL INSERT / ON CONFLICT: https://www.postgresql.org/docs/current/sql-insert.html  
    用途：唯一约束和原子 upsert；不代表跨外部系统原子性。
26. Hypothesis Stateful Testing: https://hypothesis.readthedocs.io/en/latest/stateful.html  
    用途：后续状态化动作序列生成与 shrinking。
27. OpenTelemetry Traces: https://opentelemetry.io/docs/concepts/signals/traces/  
    用途：Trace/Span 语义；本产品的业务 Action ID 独立存在。
28. Stripe idempotency docs: https://docs.stripe.com/api/idempotent_requests  
    用途：商业 API 幂等模式参考；具体参数冲突和缓存行为按官方文档版本复核，不把 Stripe 规则硬编码成协议标准。

## 证据分级规则

- **Official spec / official SDK**：协议/SDK 事实的首要来源。
- **Peer-reviewed / proceedings paper**：论文实验结论，必须注明实验范围和局限。
- **Repository implementation**：代码/README 说明，需区分已实现、计划和作者自述。
- **Blog / social post**：只作为背景线索，不单独支撑核心架构断言。
- **Our own experiment**：必须保存环境、版本、seed、配置、raw events 和 Oracle snapshot，才能成为项目证据。


## E. 最终差异化复核的补充来源

29. Google Chrome WebMCP tools: https://github.com/GoogleChromeLabs/webmcp-tools
   用途：确认 WebMCP Inspector / Evals 已有官方实现，因此 WebMCP Studio 不作为项目主方向。
30. Pascal Birchler WebMCP testing packages: https://pascalbirchler.com/testing-webmcp-with-playwright/
   用途：Playwright、Schema smoke、baseline、iframe audit 的现有覆盖参考。
31. MCP Failure Lab Observatory: https://observatory.mcplab.dev/
   用途：核对 MCP compatibility dashboard 已存在，避免声称“竞品都只有 CLI”。
32. Consumer Agent Testing Tool (CATT): https://github.com/Coverage-Cat/consumer-agent-testing-tool
   用途：最重要的端到端竞品之一，具有 MCP consumer testing、scripted/model-driven agent、service-side outcome check 和 evidence。
33. Agent Effects Testkit: https://github.com/eschmidt01/agent-effects-testkit
   用途：commit-before/after timeout、state contract、failure reduction 和 report 的最近邻。
34. AgentCheck (EMNLP 2026 Demo): https://aclanthology.org/2026.emnlp-demos.64/
   用途：MCP response intervention/replay 基线。
35. MCP 2026-07-28 Streamable HTTP spec: https://github.com/modelcontextprotocol/modelcontextprotocol/blob/main/docs/specification/2026-07-28/basic/transports/streamable-http.mdx
   用途：请求级 POST/SSE、断流取消、无 Session / 无 Last-Event-ID 的官方依据。
36. MCP Python SDK v2 release: https://github.com/modelcontextprotocol/python-sdk/releases
   用途：v2.3.0 对 2026-07-28 revision 的实现和旧版兼容路径。
37. MCP SEP-3182: https://github.com/modelcontextprotocol/modelcontextprotocol/pull/3182
   用途：Request Idempotency 提案状态；截至本快照未成为正式核心字段。
38. Oracle Locus idempotency: https://github.com/oracle/locus/blob/main/docs/concepts/idempotency.md
   用途：区分 Run 内 dedup、Effect Ledger 和下游业务幂等。
39. PostgreSQL `INSERT ... ON CONFLICT`: https://www.postgresql.org/docs/current/sql-insert.html
   用途：参考原子 key claim；只保护本数据库事务边界，不解决任意外部服务的原子性。
40. Stripe idempotent requests: https://docs.stripe.com/api/idempotent_requests
   用途：商业 API 对同 Key 参数变化行为的参考；不把 Stripe 的语义宣称为 MCP 标准。

41. MCP Python SDK v2.3.0 release notes (checked 2026-12-03): https://github.com/modelcontextprotocol/python-sdk/releases  
    用途：最新稳定版本、`httpx2>=2.10.0`、默认 SSE event size 1 MiB、HeaderMismatch 自动 re-list/retry 行为。
42. MCP Python SDK protocol versions: https://github.com/modelcontextprotocol/python-sdk/blob/main/docs/protocol-versions.md  
    用途：`Client(mode="auto")` 的 server/discover + legacy fallback、`mode="legacy"` 和现代 pin 的差异。
43. MCP 2026-07-28 Streamable HTTP exact request headers and encoding: https://github.com/modelcontextprotocol/modelcontextprotocol/blob/main/docs/specification/2026-07-28/basic/transports/streamable-http.mdx  
    用途：`MCP-Protocol-Version` / `Mcp-Method` / `Mcp-Name` / `Mcp-Param-*`、Base64 sentinel、HeaderMismatch -32020、JSON/SSE 双响应形态。
44. MCP 2025-11-25 lifecycle: https://github.com/modelcontextprotocol/modelcontextprotocol/blob/main/docs/specification/2025-11-25/basic/lifecycle.mdx  
    用途：handshake-era initialization、HTTP timeout 后 cancellation notification 的来源。

45. MCP Python SDK v2 cancellation guide: https://py.sdk.modelcontextprotocol.io/v2/handlers/cancellation/  
    用途：确认 client cancellation 如何到达 async handler；`json_response=True`（现代）和 `stateless_http=True`（legacy）会关闭对应 cancellation 行为；handler cleanup 需要在 finally 中正确处理取消。
46. MCP Python SDK v2 serving legacy clients: https://py.sdk.modelcontextprotocol.io/v2/run/legacy-clients/  
    用途：确认同一个 `streamable_http_app()` 按 protocol header 服务 2026-07-28 与 2025-11-25；legacy sessions 为进程内状态，多 Worker 需要 sticky routing；`stateless_http=True` 仅影响 legacy 路径。
47. MCP Python SDK v2 protocol versions: https://py.sdk.modelcontextprotocol.io/v2/protocol-versions/  
    用途：确认 `Client(mode="auto")`、`mode="legacy"`、现代版本 pin 的协商差异；版本 pin 不会发起 discovery。

48. MCP Python SDK Client API — HeaderMismatch handling: https://py.sdk.modelcontextprotocol.io/api/mcp/client/
    用途：核对 `Client.call_tool` 对 `HeaderMismatch` 的 re-list + 单次 retry 行为；执行记录必须区分 `CLIENT_SDK` 与 Agent retry。
49. MCP 2026-07-28 Streamable HTTP specification (official rendered docs): https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http
    用途：复核 Accept 双媒体类型、request-scoped SSE close cancellation、header/body matching、notification POST 的未规定边界。
50. MCP Python SDK v2.3.0 release page (official): https://github.com/modelcontextprotocol/python-sdk/releases
    用途：重新核查 SDK pin、`httpx2>=2.10.0` 与 HeaderMismatch retry；lockfile 创建前必须再次检查是否有更新稳定版。

51. MCP Python SDK v2.3.0 latest-release verification (checked 2026-12-03): https://github.com/modelcontextprotocol/python-sdk/releases  
    用途：本轮再次确认 GitHub Releases 页面将 v2.3.0 标记为 Latest；它要求 `httpx2>=2.10.0`，默认 SSE event 上限 1 MiB，并在 `HeaderMismatch` 后 re-list tools、最多 retry 一次。锁文件创建前仍须复核。
52. MCP 2026-07-28 official specification announcement: https://blog.modelcontextprotocol.io/posts/2026-07-28/  
    用途：维护者发布说明确认无握手/协议 Session、`server/discover`、Header routing 和 Tier-1 SDK 更新；具体请求/取消细节仍以规范正文为准。
