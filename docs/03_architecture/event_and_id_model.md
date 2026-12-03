# Event、ID 与因果关联模型

## 1. 为什么需要多个 ID

不同 ID 代表不同实体。不能只用 Trace ID 或 MCP Request ID 串联一切。

| ID | 含义 | 生成者 | 稳定范围 | 作用 |
|---|---|---|---|---|
| `run_id` | 一次测试运行 | Control Plane | 整个 Run | 聚合所有事件/产物 |
| `logical_action_id` | 一次用户业务意图，如某个退款 Case | Scenario/Agent Adapter/业务测试夹具 | 该逻辑意图及其重试 | 识别“这是同一笔业务意图” |
| `attempt_id` | 一次执行尝试 | Agent Adapter / Proxy correlation layer | 单次尝试 | 区分重试次数 |
| `parent_attempt_id` | SDK 内部重试的父 attempt | Proxy correlation layer | 单次 SDK 重试 | 关联 `attempt_origin=CLIENT_SDK` 的父子关系 |
| `mcp_request_record_id` | 本产品数据库中一条 MCP Request 记录的 UUID | Proxy/Control Plane | 单次记录 | 内部外键与事件关联 |
| `jsonrpc_request_id` | JSON-RPC request ID（保留字符串/数字原始类型） | MCP Client | 单次协议 request | 协议级匹配；不作为业务幂等身份 |
| `server_execution_id` | MCP Server handler execution | Reference Server / target adapter | 一次 handler 执行 | 关联服务端执行与协议 request |
| `effect_id` | 业务后端实际产生的写效果 | Business Backend | 一条 durable effect | Oracle 真值记录 |
| `trace_id` / `span_id` | OpenTelemetry 观测标识 | OTel instrumentation | trace/span | 技术观测关联；不替代业务 IDs |

## 2. 推荐关联图

```mermaid
flowchart LR
  R[run_id] --> A[logical_action_id]
  A --> AT1[attempt_id 1]
  A --> AT2[attempt_id 2]
  AT1 --> Q1[request record 1]
  AT2 --> Q2[request record 2]
  Q1 --> S1[server_execution_id 1]
  Q2 --> S2[server_execution_id 2]
  S1 --> E1[effect_id 1]
  S2 --> E2[effect_id 2]
  E1 --> O[Oracle result]
  E2 --> O
```

## 3. ID 分配规则

- `run_id`：MVP 统一使用 UUIDv7（时间有序）；若所选库不支持 UUIDv7，则全系统统一使用 UUID4，并在 ADR 中记录。不得混用两种版本。
- `logical_action_id`：在运行前确定，可由 Scenario 创建（例如 `refund_case_id`），不能靠模型每次重试时自由生成。
- `attempt_id`：每次 `tools/call` 逻辑尝试前创建；同一逻辑动作多次调用时变化。
- `jsonrpc_request_id`：由 MCP Client 按协议要求生成；保存原始类型和值，不把它转换成 idempotency key。
- `server_execution_id`：由 Reference Server 在 handler 入口生成；如果外部目标不支持此字段则记录为 unavailable。
- `effect_id`：由 Business Backend 在实际提交时生成。

## 4. Causal link 证据等级

每条关联必须区分 `link_method` 与 `confidence`，二者不可混用。

`link_method` 表示关联方式：
- `EXPLICIT`：双方使用同一个显式业务标识/签名上下文。
- `CONTRACT`：按 Effect Contract 中定义的业务实体和稳定字段关联。
- `HEURISTIC`：仅基于时间窗口、实体 ID 或相似 payload 推断；不得单独用于确定 PASS。
- `UNKNOWN`：无法可靠关联。

`confidence` 表示证据强度，取值为 `HIGH` / `MEDIUM` / `LOW` / `UNKNOWN`。例如 `EXPLICIT` 通常为 `HIGH`，但如果来源本身不可信仍可降级。

不要把 `traceparent` 作为业务逻辑操作关联的唯一机制。一次业务动作可以跨多个 Trace；重试可产生新 Trace。`jsonrpc_request_id` 也可能在不同连接/Session 下重复，必须与本地 `mcp_request_record_id` 区分。

## 5. 事件字段

每个事件至少包含：

```json
{
  "event_id": "uuid",
  "run_id": "uuid",
  "sequence_no": 42,
  "event_type": "proxy.response.completed",
  "occurred_at": "2026-12-03T10:00:00.000Z",
  "observed_at": "2026-12-03T10:00:00.010Z",
  "logical_action_id": "refund-case-001",
  "attempt_id": "33333333-3333-4333-8333-333333333331",
  "parent_attempt_id": null,
  "attempt_origin": "CLIENT_SDK",
  "mcp_request_record_id": "44444444-4444-4444-8444-444444444441",
  "jsonrpc_request_id": 17,
  "server_execution_id": null,
  "effect_id": null,
  "trace_id": "optional",
  "span_id": "optional",
  "source_component": "proxy",
  "protocol_revision": "2026-07-28",
  "link_method": "EXPLICIT",
  "confidence": "HIGH",
  "redacted": true,
  "attributes": {}
}
```

## 6. 双轨因果归因

**协议轨**：Agent/Client → HTTP request → JSON-RPC request → Proxy fault → Server execution → response/stream close。

**业务轨**：logical action → idempotency key / refund case → backend commit → effect ledger → Oracle snapshot。

Correlation Engine 将两轨对齐。若 Agent 每次重试都产生新 Request ID，但业务 ID 不变，仍能归为同一逻辑动作。若无法取得稳定业务 ID，只能报告 correlation confidence，不可假称精确。

## 7. Semantic Payload Fingerprint

合同定义 `effect_fields`，计算写效果相关 payload fingerprint：

- 包含：`refund_case_id`、`order_id`、`provider_payment_id`、金额 minor units、币种等会改变业务效果的字段。
- 排除：`trace_id`、`span_id`、`idempotency_key`、`attempt_id`、时间戳、request ID 等诊断/调用字段。
- `reason` 等描述字段由业务合同决定是否有业务效果；示例合同将其放入 `ignored_fields`。
- 金额不得用 float；规范化 JSON 应有明确实现和测试。

Idempotency Key 的业务身份与 payload fingerprint 是两回事：Key 确定“是哪项业务意图”，Fingerprint 确定“该 Key 对应的效果参数是否一致”。
