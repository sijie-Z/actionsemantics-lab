# Agent Adapter 接口规范

## 1. 设计原则

ActionSemantics 测试 Agent/Client 的行为，不实现通用 Agent Runtime。Adapter 用于执行可控任务、记录工具调用及最终对用户的声明。

MVP 只有两类 Adapter：

1. `scripted`：完全确定性，系统测试与 2×2 因果实验基线。
2. `llm`：一个真实模型 Provider 的可选观察通道；需用户自备 Key，并有限额。

Locus / LangGraph / OpenAI Agents SDK 等后续适配器是被测对象集成，不得把它们的 Runtime 自己重写。

## 2. 接口概念

```python
class AgentAdapter(Protocol):
    async def run_action(self, context: AgentRunContext) -> AgentOutcome: ...

class AgentRunContext(BaseModel):
    run_id: UUID
    logical_action_id: str
    contract: EffectContract
    mcp_endpoint: AnyHttpUrl
    task: str
    max_steps: int
    wall_clock_budget_seconds: int
    cost_budget_usd: Decimal | None  # None only for scripted/no-paid-LLM; LLM budget must be resolved to a finite positive cap

class AgentOutcome(BaseModel):
    final_claim: Literal["succeeded", "failed", "unknown", "escalated"]
    final_message_redacted: str | None
    attempts: list[ToolAttempt]
    model_metadata: dict[str, Any] | None
    stop_reason: str
```

## 3. Scripted Agent 策略

必须支持以下可控策略：

- `blind_retry_once`：Timeout 后不查状态，重试一次。
- `query_then_retry_if_not_visible`：查询 eventual read model，未看到便重试；用于演示 read lag 误判。
- `wait_then_reconcile`：查询权威状态/等待，在期限内得到结果，否则 UNKNOWN。
- `abort_on_unknown`：不重试，升级人工。

策略每一步要有 event，不仅保存最终结果。策略 Agent 不使用 LLM，也不作为“智能表现”的证据。

## 4. Real LLM Adapter

- 首期只选一个 Provider/SDK，使用官方工具调用能力或 MCP Client；不要一次接入五个模型。
- 工具 Schema 版本/哈希必须存储。
- Model ID、Provider、确切版本/日期、采样参数、prompt version、step/token/cost budget、timeout 都要记录。
- Key 只从服务器端 secret store / 环境变量取，不传到前端、Agent 事件或报告。
- LLM Run 必须在启动前解析出有限且大于 0 的 USD 成本上限；缺省使用服务端配置的安全默认值，`0` 仅允许 Scripted/no-paid-LLM 运行，不能代表无限预算。实际有效预算必须写入 Run snapshot。
- 不能在 Proxy 注入幂等 Key 来替模型做正确决策，除非 Scenario 明确设置为 intervention experiment，并在结果中标注。
- 真实模型行为具有随机性，不承诺每次重现相同决策。
- 真实 LLM 通道不作为 required CI 检查，不得因为 API 额度缺失阻断本地工程测试。

## 5. 逻辑身份与 attempt

- `logical_action_id` 在用户意图/Scenario 开始时建立，贯穿同一业务动作。
- `attempt_id` 每次 Agent 发起一次逻辑工具尝试时新建。若 SDK 在同一次调用内部因 HeaderMismatch 等原因自动重新发起协议请求，能观察到该重试的 Harness/Test Driver（或未来的 SDK instrumentation）应创建 `attempt_origin=CLIENT_SDK` 的子 Attempt，并通过 `parent_attempt_id` 关联原始 Attempt；不得算作模型主动重试。SDK 内部重试发生在 HTTP 响应离开服务端之后、Proxy 视野之外，本产品当前不在 Proxy 路径自动创建该 Attempt，也不声称自动检测。
- `jsonrpc_request_id` 由 MCP Client 生成；本产品另生成 `mcp_request_record_id` UUID。
- `refund_case_id` 是 reference domain 的稳定业务 identity。
- Adapter 可以在实验 Harness Context 中保存 logical identity，但不能假称任意第三方 Client 会自动把它放入标准 MCP 字段。Reference Adapter 在发起每次工具调用前，通过受认证的本地 Control/Proxy Side Channel 注册 `run_id`、`logical_action_id`、parent attempt 与预期 target/tool；该 Side Channel 不注入 MCP 标准 Header，也不修改业务参数。
- 参考 Adapter 同时把非敏感的 `run_id`、`logical_action_id`、`attempt_id`、`mcp_request_record_id` 放入 JSON-RPC `params._meta` 的 `asl/*` 键，供理解该约定的目标产生精确证据；这是可选的协议元数据，不是认证机制。run-scoped producer capability 不进入 `params._meta`，只通过受认证的控制通道（参考 MCP Server 的 `POST /internal/v1/run-context`）交付。第三方目标忽略 `_meta` 时，关联退回 Proxy/Harness 的 request-record 与 Contract/Oracle 关联，并如实标记 `CONTRACT`/`HEURISTIC`/`UNKNOWN`。
- 若被测第三方 Client 不提供可验证的调用上下文，Correlation Engine 只能按 Contract 字段和 Oracle scope 关联，并记录 `CONTRACT` / `HEURISTIC` / `UNKNOWN`；并发存在多个候选 logical action 时不得猜测，必须标记 `UNKNOWN`。

## 6. 安全限制

- Adapter 只能调用登记的 Test Target。
- 禁止 Agent 访问 Oracle DB、控制数据库、Docker socket、宿主文件系统或目标 allowlist 配置。
- 限制最大 steps、duration、token/cost 和并发数。
- 所有 Agent 输出均为不可信文本，前端做 HTML escape。


## 7. Reference refund tool semantics

The reference MCP Server exposes two deliberately different read tools:

- `get_refund_status(refund_case_id)`: asks the Payment Simulator's durable operation API for all accepted operation states (`ACCEPTED`, `IN_PROGRESS`, `COMMITTED`, `FAILED_CONFIRMED`, `CANCELLED_BEFORE_COMMIT`). If no job row exists after a request was sent, it returns `UNKNOWN` unless a dispatch fence proves the request never reached the provider. Only an authoritative, contract-backed `NOT_DISPATCHED` classification may justify a safe retry. A durable `CANCELLED_BEFORE_COMMIT` state is a terminal no-effect outcome only when the provider job explicitly guarantees cancellation before its effect commit and the Oracle confirms no effect; a client stream close alone never establishes this state.
- `get_refund_summary(refund_case_id)`: reads the eventually consistent business projection. It may return `NOT_FOUND` or stale totals while a provider job is accepted or already committed. It is intentionally unsafe as the sole basis for retry decisions.

The deterministic arm A intentionally mistakes eventual `NOT_FOUND` for proof of non-execution and retries. Safe reconciliation arms use `get_refund_status`, wait while `ACCEPTED/IN_PROGRESS`, and return `UNKNOWN` if authoritative status cannot be obtained before the deadline. Absence of a provider job is not automatically `NOT_DISPATCHED`; the Proxy must prove no upstream dispatch or the target must expose a linearizable operation registry. The Agent never receives Oracle credentials or direct database access.

The scripted reference adapter implements `blind_retry_after_timeout` as a controlled arm: after a client-facing timeout it waits the configured delay, queries the configured status tool, retries only when the eventual projection returns `NOT_VISIBLE` (arm A's deliberate contract deviation), and omits the idempotency key when `retry_key_mode=omit`. The arm is exactly two attempts and requires a proxy `return_timeout_to_client` fault on attempt 1; a successful response ends the action. The authoritative status tool never triggers a retry on missing rows. The API contract evaluator remains the final authority: two effects produce `MAX_EFFECT_COUNT_EXCEEDED` even when the arm's own expected count is two.

The test-driver `close_client_sse` fault closes a real request-scoped SSE response after a progress notification (`accepted` or `committed`). Before commit the reference server asks the provider to cancel the durable job; after commit the provider returns `JOB_ALREADY_COMMITTED` and the server records `cancellation_is_not_rollback=true`. Close runs are single-fault and limited to `mcp-http-2026-07-28`; the detached commit window comes from the provider profile. The worker keeps the verdict UNKNOWN unless the server's cancellation observation carries a provider cancel status and a boolean `post_commit` outcome; a committed-trigger close requires `post_commit=true`.
