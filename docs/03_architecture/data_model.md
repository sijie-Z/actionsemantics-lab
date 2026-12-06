# 数据模型与状态机

> 状态、outcome、ID 层与聚合规则以 `docs/03_architecture/state_model.md` 为准；本文件的实体字段是概念模型，物理列以 `database/schema.sql` 为准。

## 1. 核心实体

| Entity | 关键字段 | 职责 |
|---|---|---|
| `Project` | id, name, created_at | 用户工作空间内的项目 |
| `Target` | id, project_id, target_type, endpoint_url, protocol_profile, environment_profile, auth_ref, approved_at | MCP Server 测试目标；实际 host/IP allowlist 由服务端环境策略强制执行，不接受目标自行放宽 |
| `AgentProfile` | id, adapter_type, provider, model, config_version | 被测 Agent/Client 配置（不存明文 API Key） |
| `EffectContract` | id, version, operation, identity_fields, effect_fields, invariants | 有状态写操作契约 |
| `Scenario` | id, contract_version, protocol_profile, fault_plan, seed | 可重放测试用例 |
| `Run` | id, scenario_version, state, result, started_at, finished_at | 一次实验；`result` 是 latest `RunVerdict` 的投影 |
| `RunVerdict` | id, run_id, version, status, reason, oracle_snapshot_id, event_watermark, contract_hash, issued_at, supersedes_verdict_id | Append-only 裁决历史；version 递增，不复写旧版本 |
| `RunEvent` | id, run_id, sequence_no, event_type, attempt_origin, client_event_id, attributes | Append-only 事件；`attempt_origin` 区分 Agent、SDK 自动重试、故障注入和测试驱动器；`(run_id, source_component, client_event_id)` 是 producer 重试幂等键 |
| `ComponentCapability` | run_id, producer, token_hash, expires_at | Run 级 producer 能力；只存 hash，API 重启/多进程仍有效，按过期时间撤销 |
| `LogicalAction` | id, run_id, business_identity, status | 一次业务意图 |
| `Attempt` | id, logical_action_id, attempt_no, status, parent_attempt_id | 一次尝试；SDK 内部重试用 parent_attempt_id 关联 |
| `McpRequest` | internal `id`, attempt_id, JSON-RPC wire ID, method, tool_name, protocol_revision | MCP 请求记录；wire ID 原样保留且不作为业务身份 |
| `ServerExecution` | id, mcp_request_record_id, phase, cancellation_observed | Server handler 执行 |
| `BusinessEffect` | id, logical_action_id, effect_type, amount_minor, currency, committed_at | 后端真实效果（fixture/Oracle 结果） |
| `ProviderRefundJob` | provider_operation_id, refund_case_id, provider_payment_id, amount_minor, state, scheduled_commit_at, completed_effect_id, read_model_due_at, read_model_refreshed_at, update_read_model, read_model_delay_ms, asl_attempt_id, asl_mcp_request_id, asl_logical_action_id | Payment Simulator 接受后的持久化操作；status API 的权威来源；read-model 到期时间使刷新可跨重启恢复，并保留场景的禁用/延迟设置 |
| `ProviderIdempotencyRecord` | provider_scope, idempotency_key_digest, payload_hash, state, effect_id, response_json | Reference Payment Simulator 对稳定业务 key 去重；原始 key 不持久化 |
| `ProviderEvidenceChannel` | run_id, evidence_url, token, updated_at | Control plane 在派发前安装的 run 级证据通道；token 只在 provider 数据库内保存 |
| `ProviderEvidenceOutbox` | id, run_id, event_type, client_event_id, occurred_at, payload, attempts, last_error, delivered_at | 与业务事务同写、提交后至少一次投递的 provider 证据 outbox |
| `OracleSnapshot` | id, run_id, checkpoint, observed_at, snapshot_json, confidence；snapshot_json 含 `coverage` 和 `visibility` | 独立读状态记录 |
| `FaultPlan` | scenario_json.fault_plan, scenario.seed | 计划故障；无独立 `control.fault_plans` 表 |
| `FaultExecution` | id, run_id, fault_id, injection_layer, fault_type, scheduled_at, fired_at, completed_at, seed, status, outcome_json | 每 run 每 fault 一行；`UNIQUE(run_id, fault_id)` 是注入幂等边界，状态 `SCHEDULED -> FIRED -> COMPLETED` 或 `SCHEDULED -> SKIPPED` |
| `Artifact` | id, run_id, kind, storage_key, sha256, redaction_state | 报告/轨迹/回放文件 |

`Scenario.seed` 和 `Run.seed` 受 RFC 8785 JCS 安全整数上界（`0..2^53-1`）约束：API 模型、OpenAPI/`scenario.schema.json` 与数据库 CHECK（`ck_scenarios_seed_jcs`、`ck_runs_seed_jcs`）执行同一上界；`fault_executions.seed` 由 run seed 派生。

## 2. Run 状态机

```mermaid
stateDiagram-v2
  [*] --> QUEUED
  QUEUED --> PREPARING
  PREPARING --> RUNNING
  PREPARING --> ERROR
  RUNNING --> FINALIZING
  RUNNING --> CANCEL_REQUESTED
  RUNNING --> ERROR
  CANCEL_REQUESTED --> FINALIZING
  FINALIZING --> COMPLETED
  FINALIZING --> FAILED
  FINALIZING --> UNKNOWN
  FINALIZING --> CANCELLED
  ERROR --> [*]
  COMPLETED --> [*]
  FAILED --> [*]
  UNKNOWN --> [*]
  CANCELLED --> [*]
```

`COMPLETED/FAILED/UNKNOWN/CANCELLED` 是 Run 终态；`result` 字段再标记 PASS/FAIL/UNKNOWN/ERROR/CANCELLED。UI 不要把 `completed` 自动渲染为业务 PASS。状态与 outcome 的映射见 `state_model.md`。

## 3. Logical Action 状态

- `CREATED`
- `DISPATCHED`
- `IN_FLIGHT`
- `PENDING_VISIBILITY`
- `COMMITTED`
- `FAILED_CONFIRMED`
- `UNKNOWN`
- `CANCELLED_BEFORE_COMMIT`

不能从 `PENDING_VISIBILITY` 直接推断 `FAILED_CONFIRMED`，除非有业务契约允许的 in-flight time bound / authoritative status check。

## 4. 参考业务退款模型

业务金额统一采用 `amount_minor` 整数。例如 USD 50.00 = 5000。示例实体：

- `orders`: order_id, customer_ref, currency, total_minor, status。
- `refund_cases`: refund_case_id, order_id, requested_amount_minor, currency, state。
- `provider.payment_authorizations`: provider_payment_id, order_id, currency, captured_amount_minor。
- `provider.refund_jobs`: provider_operation_id, refund_case_id, provider_payment_id, amount_minor, idempotency_key_digest, idempotency_key_version, payload_hash, run_id, state, accepted_at, scheduled_commit_at, completed_at, completed_effect_id。
- `provider.idempotency_records`: provider_scope, idempotency_key_digest, idempotency_key_version, payload_hash, state, effect_id, response_json。
- `provider.refund_effects`: effect_id, refund_case_id, order_id, provider_payment_id, amount_minor, currency, provider_idempotency_key_digest, provider_idempotency_key_version, run_id, committed_at, provider_operation_id。
- `business.refund_read_model`: refund_case_id, visible_effect_count, visible_amount_minor, visible_status, refreshed_at；这是可能滞后的 eventual projection，不是 authoritative source。

MCP Server 与 Payment Simulator 使用不同服务身份、进程和事务边界。MVP 2x2 baseline 故意关闭 MCP Server 本地去重，由 Agent adapter 决定是否向 Payment Simulator 传递稳定 key；Provider Simulator 在收到 key 时使用 `provider.idempotency_records` 去重。Oracle 读取 `provider.refund_jobs` 的允许状态列和 `provider.refund_effects` 的允许效果列，不读取 Agent、Proxy 或 `provider.idempotency_records`；列级授权也排除 HMAC digest 和 payload hash。`oracle_service` 单独位于 `asl-oracle` 网络，目标服务不能访问。

## 5. Provider 参考幂等写入伪流程

```text
key_digest = HMAC_SHA256(provider_secret, idempotency_key) if a key is supplied else null

begin provider transaction
  if key_digest is present:
    atomically claim (provider_scope, key_digest)
    if key exists and payload_hash differs:
      reject IDEMPOTENCY_KEY_PAYLOAD_MISMATCH
    if key exists and status == COMMITTED:
      return stored result
    if key exists and status == IN_PROGRESS:
      return IN_PROGRESS (or wait according to contract)
    otherwise create IN_PROGRESS reservation
  create durable provider.refund_jobs row with unique provider_operation_id
commit provider transaction
return ACCEPTED / IN_PROGRESS according to tool contract

when durable job commits:
  in one provider-owned transaction:
    verify cumulative refund amount <= captured amount
    insert provider.refund_effects linked to provider_operation_id
    mark provider.refund_jobs COMMITTED
    if key_digest exists, mark provider.idempotency_records COMMITTED
  commit all effect/job/key updates atomically

on authoritative failure:
  mark provider.refund_jobs FAILED_CONFIRMED
  if key_digest exists, mark provider.idempotency_records REJECTED
on ambiguous external outcome:
  preserve UNKNOWN / reconcile; do not mint a new logical action/key
```

**重要限制：** Reference Payment Simulator co-locates its idempotency record and effect table in one PostgreSQL transaction at the effect-commit point. This demonstrates a provider-owned atomic boundary only. It does not solve the real-world gap where an external payment processor commits but the MCP Server or local ledger crashes before recording the result. That gap is represented by a separate fault scenario and must be reconciled through the provider's stable key/status API.

## 6. PostgreSQL 事务与锁

- Unique constraint 保证 key 唯一。
- `INSERT ... ON CONFLICT` 用于原子 claim / retrieve existing record。
- 并发测试使用明确的事务隔离和锁策略；不要只依赖应用层 `if key exists`。
- Oracle 查询使用 read-only role，并按 refund_case_id 限定数据范围。
- Run-scoped Oracle 对 coverage 采用 fail-closed：同一 case/order 下存在 `run_id IS NULL` 的 effect 或 job 时，snapshot 返回 `UNKNOWN`（`UNSCOPED_EFFECTS_PRESENT` / `UNSCOPED_JOBS_PRESENT`），不能把 scoped 计数当成完整账本。
- `observed_at` 与 `committed_at` 分开记录，避免把读模型看到数据的时间当成实际提交时间。

## 7. 初始 DDL

参见 `database/schema.sql`。DDL 是启动基线，开发中通过迁移工具管理，不要直接手改生产表。


## 8. Provider 与 MCP Server 的持久化边界

MVP 在同一 PostgreSQL 实例中使用 `business` 与 `provider` 两个 Schema、独立服务进程、独立 DB Login、独立事务。可选 `ASL_RUN_DB_PROFILE=database` 为每个 run 克隆独立数据库；仍是同一实例，不是独立故障域。MCP Server 不做本地 key 去重（2x2 baseline 固定关闭）；Payment Simulator 负责 `provider.refund_jobs`、`provider.idempotency_records` 和 `provider.refund_effects`。Oracle 只读 `provider.refund_jobs`、`provider.refund_effects` 和明确允许的 read-model view，不读幂等记录。

这足以在应用/服务事务边界间模拟“provider 已提交、MCP Server 尚未记录响应”的窗口，但不是独立 PostgreSQL 实例或独立故障域。不要声称验证了跨数据库物理故障；更强 profile 留给 P2。
