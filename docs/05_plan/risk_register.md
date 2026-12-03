# 风险登记表（Risk Register）

| ID | 风险 | 概率 | 影响 | 预防/缓解 | 触发时动作 |
|---|---|---:|---:|---|---|
| R-01 | CATT / Agent Effects 等竞品覆盖相同端到端链路 | 高 | 极高 | Day 7 竞品 parity test；测试真实当前 commit | 停止独立平台差异化宣传，考虑插件/扩展/贡献上游 |
| R-02 | MCP SDK v2 对旧协议/取消行为支持与预期不同 | 中 | 高 | Gate 0 实测，不预设 SDK 承诺等于每个 Client 行为 | 收窄兼容范围并记录支持矩阵 |
| R-03 | Proxy 断开无法传播到上游 Server | 中 | 高 | 分开记录 downstream disconnect/upstream abort/server cancellation | 将特定行为放到 reference server hook，不伪装透明代理能力 |
| R-04 | Late commit 需要服务端测试 Hook，无法对任意目标注入 | 高 | 高 | 将 Reference Server + Payment Simulator 作为一等测试目标 | 对外部 Target 只报告可观测层级 |
| R-05 | Oracle 无法获得权威业务状态 | 中 | 极高 | 只支持明确的只读 Oracle Adapter；先验证真值来源 | 输出 UNKNOWN，不给 PASS |
| R-06 | Causal correlation 误把两个合法部分退款当重复效果 | 中 | 高 | 用 refund_case_id / contract effect identity；业务契约定义合法多 effect | 结果降为 HEURISTIC/UNKNOWN，要求契约完善 |
| R-07 | LLM 行为随机，PoC 不重复失败 | 高 | 中 | Deterministic lane 验证系统；LLM lane 作观察 | 不以模型翻车作为通过条件 |
| R-08 | 读模型延迟和业务执行状态混淆 | 高 | 高 | 分开 authoritative ledger 与 eventual read model | 未到期限标 PENDING，期限到仍不确定标 UNKNOWN |
| R-09 | 过度依赖 MCP 2026-07-28 新版本，用户实际环境仍有旧版本 | 中 | 中 | 双 Profile、真实协商版本记录 | 旧版本兼容列为有限支持，不声称所有 Client 都兼容 |
| R-10 | Proxy 改写请求影响实验有效性 | 中 | 高 | 默认 byte/semantic transparent；所有 mutation 明确记事件 | 作废该 Run 并重跑 |
| R-11 | SSRF / 误连生产环境 | 中 | 极高 | localhost-only 默认、DNS/IP allowlist、no public default | 拒绝连接；安全事件记录 |
| R-12 | 敏感数据泄漏到 Timeline/报告 | 中 | 极高 | Schema-aware redaction、只保存必要字段、导出再脱敏 | 撤销公开 Artifact、轮换凭证、修复后重发 |
| R-13 | 同 Key payload canonicalization 错误 | 中 | 高 | 规范化规则明确；amount integer minor units；golden tests | 版本化 canonicalization，不静默重算历史 Fingerprint |
| R-14 | 2×2 设计混淆模型策略与服务端能力 | 中 | 高 | Deterministic Agent 做因果对照；LLM 独立观察 | 重新运行，不对混淆实验作因果结论 |
| R-15 | 8–10 周单人范围超载 | 高 | 高 | P0-first、三个页面、先 Refund 单场景 | 延迟订单/库存扩展，保持完整退款闭环 |
| R-16 | 假设新协议 Header 可代替解析 Body | 中 | 高 | Body 是 JSON-RPC 权威载荷；Header 仅早期路由和一致性检查 | 拒绝不一致请求，记录 protocol violation |
| R-17 | 把 OTel Trace ID 当业务 Action ID | 中 | 高 | 分离 run/action/attempt/request/effect IDs | 修正数据模型并重跑证据关联 |
| R-18 | 误称 Exactly-Once 或“绝不重复” | 中 | 高 | 所有文案由 PRD/报告模板约束 | 修订文案，解释测试边界与条件 |
| R-19 | 参考项目 License/NOTICE 不兼容 | 中 | 中 | 不复制源码；锁 commit、核查 license、生成 SBOM | 删除不合规代码/替换依赖 |
| R-20 | Online Demo 变成可运行任意目标的攻击代理 | 低 | 极高 | 静态冻结数据，只读 API，禁止用户输入 Target | 关闭 Demo 并检查数据/网络日志 |
| R-21 | SDK 自动 HeaderMismatch 重试被误计为 Agent 主动重试 | 中 | 中 | 标记 `attempt_origin=CLIENT_SDK`；分别记录客户端 SDK 内部重试和 Agent tool-call 决策 | 按来源重算实验指标，必要时重跑 |
| R-22 | 仅用 wall-clock sleep 推断 commit phase，导致故障标签不可信 | 中 | 高 | 使用可信 event gate / fixture phase marker；同时记录 scheduled_at 与 fired_at | 将该样本降为 HEURISTIC/UNKNOWN，不纳入确定性结论 |
| R-23 | 单 PostgreSQL 实例被误述为独立故障域或跨库事务验证 | 中 | 高 | 明确 MVP 只证明独立服务/角色/事务边界；物理 DB 隔离留待增强 profile | 修订报告和营销表述，新增分离 DB 实验后再声明 |
| R-24 | 应用 DB 角色权限过宽，破坏 append-only ledger / immutable evidence | 中 | 极高 | 显式按表授予 SELECT/INSERT/UPDATE；run events/snapshots/contracts/scenarios/effects 禁止 UPDATE/DELETE | 立即撤销过宽权限，重跑授权负向测试 |
| R-25 | Control API / BFF 缺少可执行的认证与 CSRF 契约 | 中 | 极高 | FastAPI Bearer + server-side BFF token + signed HttpOnly session + same-origin/CSRF 检查 | 阻止公开部署，补齐 auth gate |
| R-26 | “Protocol Conformance”措辞被误解为完整 MCP 官方合规认证 | 中 | 中 | 使用 profile-scoped lifecycle behavior wording；明确非完整 conformance suite/官方认证 | 修正文案和演示材料 |
| R-27 | 现代 Streamable HTTP `Accept` / cancellation 语义测试不完整 | 中 | 高 | 要求 Accept 同时支持 JSON/SSE；现代取消用请求级 SSE close，旧 `notifications/cancelled` 单独测试 | 重新执行协议 Gate 0 |
| R-28 | 服务账号对跨 Schema 投影表缺少 USAGE/权限，导致开发环境“授权存在但运行失败” | 中 | 中 | 将角色权限按真实 SQL 访问矩阵测试；每个角色执行最小读写 smoke test | 修正显式 schema/table grants 并重跑 ACL 测试 |
| R-29 | 无状态签名 UI Cookie 在清除前无法服务端撤销，被复制的 Cookie 可用至过期 | 低（local-only） | 中 | 短会话 TTL、HttpOnly/SameSite、CSRF；明确 MVP logout 仅清 cookie，不宣称 server-side revoke | 公开/多用户部署前引入持久 Session Registry 和撤销机制 |

## 风险复审节奏

- Gate 0 结束：复审 R-01、R-02、R-03、R-16、R-21、R-24、R-25、R-27、R-28。
- PoC Day 7：复审 R-01、R-04、R-05、R-06、R-14、R-22、R-23。
- M4：复审因果归因、实验有效性和 LLM 成本。
- Release：复审安全、隐私、许可、R-29 会话撤销限制和所有公开差异化陈述。

