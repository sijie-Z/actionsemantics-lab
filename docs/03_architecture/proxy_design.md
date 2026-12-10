# Protocol-aware MCP Proxy 设计

## 1. 责任边界

Proxy 是受控测试环境中的协议观察与故障注入组件，不是通用企业 API Gateway，不是业务事务管理器，也不是生产中间人。

必须区分：

1. client-facing connection/stream 生命周期；
2. proxy-to-server upstream request 生命周期；
3. MCP Server handler 生命周期；
4. downstream business operation 生命周期。

一次连接关闭可能发生在任意一个阶段；不能自动推断其他层已经取消或回滚。

## 2. 数据路径

### 正常路径

1. 接收客户端 HTTP request。
2. 校验协议 profile、HTTP method、Content-Type、大小限制和必需 Header。
3. 流式解析 JSON-RPC envelope（需要完整 Body 才能做严格 method/name 一致性验证；不能只凭 Header 执行业务判断）。
4. 生成 proxy event / attempt correlation metadata；默认不修改业务参数。
5. 转发上游请求，保留协议需要的 Header，剥离 hop-by-hop Header。
6. 如果上游响应是 SSE，逐事件/分块转发，执行 backpressure；禁止先缓存完整响应。
7. 记录响应完成、下游断开、上游断开、取消尝试及可观测结果。

### Header 与 Body 一致性

- For modern request POSTs, preserve/validate `Accept` containing both `application/json` and `text/event-stream`; do not buffer request-scoped SSE. `MCP-Protocol-Version` 必须与 Body `_meta.io.modelcontextprotocol/protocolVersion` 一致；`Mcp-Method` 对现代请求必需，`Mcp-Name` 对 tools/call、resources/read、prompts/get 必需。
- `Mcp-Method` / `Mcp-Name` 用于快速路由、策略选择和诊断；Header names case-insensitive，values case-sensitive。
- `Mcp-Name` 的 Base64 sentinel `=?base64?{...}?=` 必须按规范解码后比较。
- `Mcp-Param-*` 仅映射 `x-mcp-header` 标注的 tool input schema 字段；未知 custom header 必须原样 forward，不可作为本产品逻辑 ID / idempotency 通道。
- 关联身份使用 JSON-RPC `params._meta` 中的非敏感 `asl/*` 键（run、logical action、attempt、request record）。Proxy 读取 request record 以关联自己的事件，但绝不改写业务参数；run-scoped capability 不进入 `_meta`，只通过受认证的本地控制通道交给参考 MCP Server。
- JSON-RPC Body 是请求方法和 tool params 的权威来源。
- 对现代 Profile，要求版本/方法/名称 Header 与 Body 对应；不一致时默认在转发前拒绝，并返回 400 / -32020（当 Proxy 承担协议终止/验证责任时）。若只做透明中继，则保留并观察目标 Server 的拒绝结果。
- 兼容旧 Profile 时遵从对应版本的规范，不把现代 Header 强行要求给旧客户端。
- 不允许根据 `Mcp-Name` 单独判断退款金额、订单号或业务逻辑身份。

## 3. 故障注入责任矩阵

| 故障 | 注入所有者 | Proxy 能力 | 备注 |
|---|---|---|---|
| Request drop before upstream | Proxy | Yes | Server 不应看到请求 |
| Client-facing timeout | Proxy | Yes | 上游是否继续取决于是否已发送/取消 |
| Drop response after commit | Proxy + reference server phase signal | Yes, if commit signal known in fixture | 外部目标没有 commit signal 时只能观察，不能声称在提交后注入 |
| Close client SSE | Proxy/client test driver | Yes | 记录是否尝试 abort upstream |
| Propagate upstream cancellation | Proxy transport adapter | Best effort / observed | 不等于 server handler 已停止 |
| Detached late commit | Reference server/business backend | No, not for arbitrary DB | 必须用持久化 job/test hook 控制 |
| Read-model lag | Read model simulator | No, not arbitrary external DB | authoritative ledger 与 read model 分开 |
| Duplicate delivery | Proxy test schedule | Yes, explicit mode | 标记是 proxy redelivery，不伪装 Agent retry |

## 4. SSE 流处理

- 使用 ASGI streaming response 或等价流式实现。
- 不读取完整 `response.content` 后再返回。
- 监听 ASGI `http.disconnect` 或客户端连接取消信号。
- 对上游 HTTPX 请求执行有界取消/关闭，并记录 `upstream_abort_requested`。
- 如果上游 transport 不能证明服务端取消，事件必须是 `CANCEL_PROPAGATION_UNKNOWN`。
- 用 `try/finally` 关闭响应体、HTTP client stream、后台任务句柄。
- 设置最大响应时长、最大单事件大小和最大总传输字节数；SDK v2.3.0 默认单 SSE event 上限为 1 MiB，Proxy 和 SDK 的限制应明确配置并测试。
- 现代 `tools/call` 只有在响应 `Content-Type: text/event-stream` 时才进行 close-as-cancel 测试；如果服务返回 JSON，该测试应标记不适用/未执行。

## 5. 事件序列

推荐事件：

- `proxy.request.received`
- `proxy.request.rejected`
- `proxy.headers.validated`
- `proxy.body.parsed`
- `proxy.header_body.mismatch`
- `proxy.upstream.request.started`
- `proxy.client_stream.closed`
- `proxy.upstream.abort.requested`
- `proxy.upstream.connection.closed`
- `proxy.response.first_byte`
- `proxy.response.completed`
- `proxy.response.dropped`
- `proxy.fault.scheduled`
- `proxy.fault.fired`

故障注入以 `control.fault_executions` 为幂等账本：控制 API 插入 `SCHEDULED` 行时追加一次 `proxy.fault.scheduled`；Proxy/Worker 只有在原子 `SCHEDULED -> FIRED` 认领成功后才追加 `proxy.fault.fired`。Proxy 遵守 `max_fires`，只在上游非 5xx 响应上注入，并在事件中记录 `trigger_observed`。完整矩阵见 `docs/03_architecture/fault_capability_matrix.md`。

实现状态（Batch 3）：产品 run 使用的 in-process Proxy 会把 `proxy.request.received`、`proxy.request.rejected`、`proxy.headers.validated`、`proxy.header_body.mismatch`、`proxy.upstream.request.started`、`proxy.response.first_byte`、`proxy.response.completed`、`proxy.response.dropped`、`proxy.client_stream.closed`、`proxy.upstream.abort.requested` 和 `proxy.fault.fired` 全部送入 control event sink。Standalone Compose Proxy 在配置 `ASL_PROXY_EVIDENCE_URL` 与 `ASL_PROXY_EVIDENCE_TOKEN` 后，会对携带 `X-ASL-Run-Id` 的请求把同一组 `proxy.*` 事件以 best-effort 后台队列转发到 `POST /internal/runs/{run_id}/proxy-events`（独立的 proxy evidence bearer，非控制令牌；事件类型白名单、属性 4 KiB 上限；队列满时丢弃并计数）。它会按请求的 `X-ASL-Run-Id` 从控制面拉取该 run 的 proxy-layer fault（独立 evidence bearer，60s 缓存，拉取失败按无 fault 处理，max_fires 按 run/fault 计数）；响应仍然缓冲；legacy 会话的 GET 回传通道与 DELETE 会话终止现已透明转发（不注入 fault）。未配置或请求未携带 run id 时只做协议透明转发，不能据此声称 per-run Proxy 证据。

服务端事件必须由 Server 自己产生，不能由 Proxy 猜测：

- `server.execution.accepted`
- `server.execution.cancel_observed`
- `server.downstream.accepted`
- `server.commit.started`
- `server.commit.completed`
- `server.response.started`

## 6. 代理透明性

无故障模式必须通过协议级测试，证明 Proxy 不改写 JSON-RPC ID、业务 params 或有效响应。允许增加内部观测 Header 的实验需要明确列入 scenario，并保证不影响目标服务语义。默认不注入业务 `idempotency_key`、logical_action_id 或自定义 metadata。

如果目标不支持显式关联 Header，则在测试夹具/Adapter/服务端日志上关联，不伪造标准协议保证。

## 7. 安全

- URL 默认仅允许本机和 Compose 私网测试 Target；allowlist 使用精确 `scheme://host:port` origin，DNS 校验后必须连接到已批准地址，不能仅按 hostname 字符串匹配。
- DNS resolve 后再次验证 IP；阻止 metadata、link-local、private/loopback 逃逸（明确 allowlisted fixture host 除外）。
- 校验 Host、Origin 和协议需要的安全头；不能把 Proxy 变成开放 SSRF 中继。
- 限制 Body、Header、SSE frame、连接数和 duration。
- 日志保存结构化脱敏信息，默认不保存原始凭证和完整 body。
- 不允许 HTTP request smuggling 的歧义 Content-Length / Transfer-Encoding 组合。

## 8. 事件门控与可重复性

故障计划必须以可观测事件作为 gate（如 `server.downstream.accepted`、`provider.effect.committed`），再使用相对 `at_ms` / `delay_ms`；不要只用从 Run 开始计算的固定 sleep 来推断 commit phase。Proxy 不能凭时间猜测 commit 已发生。Reference Server / Payment Simulator 通过仅在 `ASL_TEST_MODE=true` 下启用的测试事件通道发布 phase marker。对没有可信 marker 的外部 Target，只能给出 heuristic/unknown 结论。

## 9. 设计限制

- 不支持任意 stdio 代理（P2）。
- 不做 TLS MITM。
- 不对任意外部支付服务注入数据库 commit 延迟。
- 不承诺所有 MCP Client 都实现同样的断开/取消行为。
- 不把 Proxy 观察到 TCP close 当作 MCP Server 确认取消。
