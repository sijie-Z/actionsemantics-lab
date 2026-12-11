# 安全威胁模型与隔离要求

## 1. 安全目标

ActionSemantics 是测试工具，天然会对请求断连、重复投递、延迟、畸形响应和业务写操作进行干预。错误配置可能触及真实业务。因此默认安全必须是 fail-closed。

## 2. 保护资产

- 用户的模型 API Key、MCP Authorization Token、Cookie。
- MCP Server 凭证和测试目标地址。
- Oracle 凭证和隐藏评分逻辑。
- 业务模拟器中的订单/退款数据。
- 故障场景、原始事件和可分享报告。
- 用户自有 MCP Server 的测试环境。

## 3. 主要威胁

| Threat ID | 威胁 | 风险 | 必须的控制 |
|---|---|---|---|
| T-001 | 测试目标误配成生产支付 URL | 真实扣款/退款 | 默认只允许 localhost/Compose；公网拒绝；无生产 credentials |
| T-002 | SSRF：用户输入任意 MCP URL | 访问云 metadata/内网管理服务 | URL allowlist、解析 DNS 后校验 IP、禁止 link-local/metadata/private ranges（除明确 Compose hostname） |
| T-003 | Oracle 凭证泄漏给 Agent | 评分作弊/数据泄漏 | Oracle 独立进程/凭证；Agent env 不包含 Oracle secret |
| T-004 | 报告泄漏 Authorization/PII | 账户或客户数据泄漏 | 默认 redaction、字段 allowlist、下载前提示 |
| T-005 | Proxy 意外更改工具参数 | 测试结果不可信 | 默认透明；mutator 必须显式启用并在报告标注 |
| T-006 | Agent 操纵测试/Oracle | 假通过 | Oracle 独立信任域；Agent 不可访问 DB/评分 endpoint |
| T-007 | 重放历史调用触发副作用 | 重复真实动作 | Replay 仅使用 sandbox fixture；每次重置；不可将历史请求直接回放到外部生产 Target |
| T-008 | 异步任务失控/后台任务泄漏 | 服务资源耗尽 | run deadlines、bounded concurrency、shutdown cleanup、task registry |
| T-009 | Docker socket 泄漏 | 容器逃逸/宿主控制 | 不向 Agent/MCP target 挂载 Docker socket |
| T-010 | 日志注入/Prompt Injection 数据进入 UI | 分析/操作误导 | 所有 Tool Description/Result 作为 untrusted data；HTML escape；不执行内容 |
| T-011 | 被测 Server 利用 Proxy 做 header smuggling | 绕过路由或注入 | 标准 HTTP parser、禁止歧义 Content-Length/Transfer-Encoding、header/body一致性校验 |
| T-012 | 错误关联导致误报重复效果 | 错误工程结论 | 显示 correlation confidence；HEURISTIC 不可用于 PASS/FAIL 确认 |
| T-013 | localhost 浏览器页面被跨站请求伪造/Host rebinding | 本地 API 被滥用或启动危险测试 | API 只绑定 loopback/内部网络；精确 Origin allowlist；CSRF token；校验 Host；不启用 wildcard CORS；state-changing endpoint 要求 CSRF 与认证 |
| T-014 | HMAC 密钥缺失/弱密钥/轮换错误 | 幂等摘要可被猜测或历史 Key 无法匹配 | 使用 32+ 随机字节 secret；版本化 key id；不记录 secret；保留期内支持旧 key digest 验证 |

## 4. 网络与部署规则

- 默认只监听 `127.0.0.1`，Compose 内部服务通过私有 network 通信。
- 默认不开放公网 ingress。
- Browser mutation API 必须验证 `Host`、精确 `Origin`、CSRF token 和 session/本地 API auth；禁止 `Access-Control-Allow-Origin: *` 与凭证模式组合。若通过 Next.js 同源 BFF 访问 FastAPI，FastAPI 仅接受受信任内部来源。
- 目标必须匹配 exact scheme/host/port allowlist；DNS 解析后校验所有 A/AAAA 地址，拒绝未批准地址，并确保实际连接使用已验证的解析结果（或由受控 resolver/transport pin 该地址），不能校验一次后再让 HTTP client 自行重新解析。每次 redirect 必须重新校验；MVP 默认禁止跨 origin redirect。IPv4-mapped IPv6、loopback、link-local、private、multicast、unspecified 和 metadata 地址都要检查；仅允许明确列出的 Compose service host。
- 不允许目标 MCP Server 访问 Oracle/control DB。MCP Server 只能访问其 `business` schema role；Payment Simulator 只能访问 `provider` 和必要 projection；Oracle 是独立只读账号。
- 可选将外部 egress 默认 deny；需要测试特定上游时，用显式 mock/allowlist。
- 线上 Demo 只渲染静态预录结果，不接用户任意 MCP URL。

## 5. 凭证管理

- 本地使用 `.env`，`.env` 不提交。
- 环境变量按服务最小权限注入。
- Web UI 不回显 API Key；只显示“已配置/未配置”和部分遮罩。
- 日志 redaction 不得依赖单一正则，按 header 名和 schema 字段进行 allow/deny list。
- 报告导出先运行 redaction，并在 manifest 中记录 redaction profile 版本。

## 6. Oracle 安全

- 使用独立只读 PostgreSQL role。
- Provider idempotency key 使用 HMAC digest 存储；不得将原始 key 或 HMAC secret 写入 Control Plane、Oracle、事件、报告或前端。HMAC secret 只存在于 Payment Simulator secret 环境；key rotation 必须版本化，并保证有效幂等保留期内可识别旧 digest。
- 限定 schema/table/view 权限，禁止读取用户无关表。
- Query 必须参数化，按 `refund_case_id` / scenario entity scope 限定。
- 不允许被测 Agent 获得 oracle result 内部原始行以外的信息；Agent 只获得其真实工具响应。
- Oracle 输出应包括 `source`, `observed_at`, `query_version`, `snapshot_hash`, `confidence`。

## 7. 测试隔离

- 所有测试数据为合成数据。
- 对外 MCP Server 接入只允许用户明确批准的 staging/test target。
- Fault injection 运行前展示目标、协议版本、故障和副作用风险，并要求确认。
- MVP 不提供“生产流量中间人”模式。
- 不可逆副作用只在 reference simulator 或明确标注的专用测试系统中执行。

## 8. 报告与数据治理

- 原始请求体可配置不保存；默认只存必要字段和 redacted representation。
- 对金额/实体 ID 的保留应符合用户选择；公开 Demo 使用虚构数据。
- 证据文件生成 SHA-256 manifest；哈希只证明文件与 manifest 一致，不证明作者身份或不可篡改来源，除非另行签名。
- 保留期 MVP 可配置 7/30/90 天；删除时同时清理 artifacts 和 DB references。

## 9. 安全验收

- SSRF 测试覆盖 `127.0.0.1`、`169.254.169.254`、IPv6 loopback/link-local、DNS rebinding 情况。
- 报告中不出现测试 API Key 的明文。
- Agent 容器无法访问 Oracle DB。
- Replay 无法访问公网目标。
- Header smuggling / size limit / malformed JSON 测试通过。
- 默认服务监听地址和 Docker 权限经过检查。
- FastAPI 的 `/docs`、`/redoc`、`/openapi.json` 必须禁用或 Bearer 保护；缺失/错误 token 返回 401，不是 403。
- HTML 报告对不可信 tool output/agent trace 做转义，并设置 CSP / anti-clickjacking，或在 limitations 中明确记录缺口。

## 10. Known local single-user limitations (accepted, not hidden)

- **No RLS.** `control` roles can read all projects; `project_id` is a grouping key, not a security boundary. Multi-tenant isolation is out of MVP scope.
- **Evidence is not tamper-proof.** `asl_control_rw` can `UPDATE control.runs.result` and INSERT `run_events`/`oracle_snapshots` rows. Append-only grants prevent UPDATE/DELETE of evidence, but do not prove authorship. Local single-user trust is assumed; do not describe the local database as an independent tamper-evident store.
- **Producer capabilities are bearer capabilities.** Control stores only token hashes (`control.component_capabilities`) and revokes by expiry or an explicit operator action (`POST /api/v1/runs/{run_id}/capabilities/revoke`). Revocation sets `revoked_at`/`revoked_by`/`revoked_reason`, appends `security.component_capability.revoked` in the same transaction, and rejects the capability immediately; token hashes are never returned or placed in the event. Revocation is never automatic at finalization, so late detached-commit and outbox evidence remains deliverable until expiry or an explicit operator decision. The Payment Simulator stores its run token in `provider.evidence_channels` so detached commits and restart recovery can deliver evidence; a reader of the local provider database can read that token. Tokens are run-scoped and producer-scoped. The reference MCP server receives its own `mcp_server` capability over an authenticated server-to-server control channel (`POST /internal/v1/run-context`, bearer `ASL_MCP_CONTROL_TOKEN`, loopback/allowlisted evidence URL), never in tool arguments or JSON-RPC `params._meta`; it can use the capability only for `mcp_server` events, and that capability is rejected 60 seconds after run finalization (`ASL_MCP_CAPABILITY_TERMINAL_GRACE_SECONDS`) in addition to expiry. A target that does not implement the control route simply runs without component evidence; the Proxy/Harness request-record correlation remains the fallback. The provider token is never placed in MCP tool arguments or `_meta`; the Oracle token is only sent in headers to the Oracle service. Channel registration requires `ASL_PAYMENT_EVIDENCE_TOKEN` (fails closed when unset) and an exact `/internal/run-events/{run_id}` URL. Every Payment Simulator `/internal/*` route (refund create, cancel, job status, channel registration) requires a per-caller bearer: `ASL_PAYMENT_API_TOKEN` for the control API or `ASL_PAYMENT_MCP_TOKEN` for the MCP server. The legacy shared `ASL_PAYMENT_INTERNAL_TOKEN` is ignored unless `ASL_ALLOW_LEGACY_PAYMENT_BEARER=true`, and even then it cannot register evidence channels (only the API caller can). A blank token set fails closed with 503 and a missing/wrong bearer returns 401. These service-to-service bearers are network boundaries, not replacements for the run-scoped producer capabilities. Compose uses local-only placeholders; override them on any shared or non-loopback host. An explicit run cancel attempts to cancel non-terminal provider jobs; a committed effect is never rolled back and a worker crash never auto-cancels.
- **Provider evidence delivery is at-least-once.** The outbox can deliver a duplicate after a timeout; ingest deduplicates by `(run_id, source_component, client_event_id)`. This is evidence idempotency, not exactly-once business execution. A failing delivery backs off from 1 s to 60 s, is abandoned after 20 attempts or 30 minutes into a dead-letter state, and keeps its payload for an authenticated manual replay (`GET /internal/v1/evidence-outbox/status`, `POST /internal/v1/evidence-outbox/{id}/replay`); dead letters are never auto-deleted.
- **No server-side session revocation.** The signed session cookie is stateless; a copied cookie is valid until expiry (≤8h). This is R-29.
- **Single PostgreSQL instance is not a physical failure domain.** `business`/`provider` are separate schemas/roles/transactions. The optional `ASL_RUN_DB_PROFILE=database` clone separates run data physically, and `compose.provider-isolated.yml` separates the provider ledger onto another local instance; these remain local single-node processes, not a managed failure domain. Do not claim HA/failure-isolation guarantees.
- **Retention/purge is owner-operated.** No application DELETE role exists; a dedicated retention tool/role is future work.
