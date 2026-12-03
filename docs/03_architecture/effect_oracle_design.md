# Independent Effect Oracle 设计

## 1. Oracle 的目标

Oracle 的职责是独立读取测试业务系统的权威状态，判定指定逻辑操作造成了哪些持久化业务效果。Oracle 不负责推断 Agent 意图，也不替代业务服务实现幂等。

**Oracle 的证据来源必须独立于被测 Agent 的自然语言输出、MCP response 和 Proxy log。**

## 2. Status lookup semantics

`get_refund_status(refund_case_id)` queries all durable provider jobs for that reference refund case and returns the per-operation states plus an aggregate. It must not silently pick the newest attempt. If any accepted job is still `ACCEPTED`/`IN_PROGRESS`, the aggregate is pending; if one or more jobs are committed, return all committed effect references and let the Oracle detect whether the contract maximum was exceeded. **No row found is not, by itself, proof of `NOT_DISPATCHED`**: a request may still be in flight before the provider records its durable job. Return `UNKNOWN` unless the fixture can prove a dispatch fence (e.g. Proxy proves the upstream request was never sent, or the target contract provides a linearizable operation registry / bounded acceptance guarantee).

`get_refund_summary(refund_case_id)` reads only the deliberately lagging projection. `NOT_FOUND` from this tool is never sufficient evidence to retry or classify as not dispatched.

## 3. 参考退款域的数据

- `orders`：订单主数据。
- `refund_cases`：用户/测试夹具创建的一次逻辑退款意图。
- `provider.refund_effects`：Payment Simulator 实际提交的每条退款效果；这是 reference fixture 的 authoritative ledger。
- `provider.payment_authorizations`：Payment Simulator 的合成支付授权金额基线。
- `provider.refund_jobs`：持久化业务操作状态，用于识别 ACCEPTED/IN_PROGRESS/COMMITTED；Oracle 可以只读该状态，但实际效果数量仍以 `provider.refund_effects` 为准。
- `provider.idempotency_records`：Provider Simulator 的幂等预留/结果账本，存 HMAC digest 而非原始 Key。Oracle 不依赖它判断真实效果。
- `business.refund_read_model`：模拟可能滞后的查询视图。
- MCP Server 在 MVP 2x2 baseline 中不做本地 key 去重；避免本地 ledger 掩盖 provider key 因素。

## 4. Oracle 查询范围

每次 Run 开始时记录 scoped baseline：

- `refund_case_id`；
- `order_id`；
- `provider_payment_id`；
- 已存在 effect count；
- 已存在总金额（minor units）；
- 已存在 currency 集合；
- 最近 effect IDs 与 commit timestamps；
- 查询源、查询版本、观察时间和 snapshot hash。

Run 结束/观察 checkpoint 时执行同范围的最终查询。Oracle 只对当前 logical action 关联的测试业务实体做判断，不做全库 diff 猜测。Provider `refund_jobs` 提供权威的 ACCEPTED/IN_PROGRESS 状态；`business.refund_read_model` 只用于演示 eventual visibility，`Not Found` 不构成未 dispatch 证据。MVP 通过独立的 Payment Simulator 进程/DB role/transaction 写 `provider.refund_effects`；底层仍使用单个本地 PostgreSQL 实例，因此不能把它描述为独立物理数据库容灾测试。

### Baseline-to-final delta rules

- Every Run stores both `baseline_snapshot_id` and `final_snapshot_id` for the same scoped `refund_case_id` / `logical_action_id` and the same authoritative source version.
- Reports expose `baseline_effect_count`, `final_effect_count`, and `delta_effect_count`; amount fields follow the same baseline/final/delta convention. `effect_count` or `total_amount_minor` without a stated observation window is ambiguous and must not be emitted as the Run's effect result.
- `delta_effect_count = final_effect_count - baseline_effect_count` is valid only when the source is append-only/monotonic, both snapshots are authoritative, both use the same scope/currency, and no retention/deletion/ledger correction occurred during the Run.
- If the source is mutable, snapshots cannot be reconciled, a row disappears, currency scope changes, or the authoritative source is unavailable, set the delta to `null` and verdict to `UNKNOWN` (or `ERROR` if the harness itself is invalid); never clamp a negative delta to zero.
- For the reference fixture, `provider.refund_effects` is append-only and each Run receives a fresh `refund_case_id`; record the source and snapshot hashes so the delta can be independently reproduced.

## 5. 真值等级

| 证据状态 | Oracle result | 可否判定 PASS/FAIL |
|---|---|---|
| authoritative ledger 可读，scope 唯一 | `COMMITTED` / `FAILED_CONFIRMED` / `CANCELLED_BEFORE_COMMIT` | 可以，按 Contract |
| 只有 eventual read model 尚未可见 | `PENDING_VISIBILITY` | 不可以；继续等待 |
| 权威数据源不可用/超时 | `UNKNOWN` | 不可以 |
| 通过时间窗口/相似 payload 推断关联 | `UNKNOWN` 或 correlation `HEURISTIC` | 不可做确定 PASS/FAIL |
| authoritative ledger 显示零效果，且独立传输证据/线性化 dispatch fence 证明未 dispatch | `NOT_DISPATCHED` | 可以按 Contract 判定 |

## 6. Effect Contract 计算

Contract 至少定义：

- `identity_fields`：标识一项业务意图的稳定字段（如 `refund_case_id`）。
- `effect_fields`：决定实际业务效果的字段（如 `order_id`, `provider_payment_id`, `amount_minor`, `currency`）。
- `ignored_fields`：尝试/诊断字段（如 request ID、trace ID、timestamp）。
- `max_effects_per_action`：该逻辑操作允许的最大效果数。
- `idempotency`：Key 字段、scope、same-payload policy、mismatch policy。
- `reconciliation`：状态查询工具、可见性策略、等待上限和 UNKNOWN 行为。
- `invariants`：可执行的断言。

### Semantic Payload Fingerprint

具体规范见 [`canonicalization_spec.md`](canonicalization_spec.md)。要点：仅对 `effect_fields` 与实际存在的 `optional_effect_fields` 计算规范化指纹；`identity_fields` 用于逻辑操作分组，二者职责不同；`ignored_fields` 必须从指纹中排除。金额使用整数 minor units，禁止 JSON 浮点数。样例中的 `reason` 是描述字段，列入 `ignored_fields`，不参与幂等 Payload Hash。

## 7. Idempotency reference implementation

在 Reference Server / Payment Simulator 内演示下游原子幂等：

- 一个逻辑 key 对应一个 effect payload fingerprint。
- 第一请求原子插入幂等记录并开始操作。
- 并发的同 Key / 同 fingerprint 请求只能得到同一个 in-progress/committed result。
- 累计退款金额不得超过 provider payment authorization 的 captured amount。
- 同 Key / 不同 fingerprint 必须产生确定冲突（如 domain error code `IDEMPOTENCY_KEY_PAYLOAD_MISMATCH`），不能执行第二次。
- Reference Provider Simulator 将 idempotency reservation 与最终 effect commit 分阶段持久化；最终 effect row 与 provider idempotency status 在 provider-owned transaction 中一起提交。真实外部支付服务与 MCP Server 不共享事务时，必须显式模拟“外部成功、本地观察/记录前崩溃”的窗口；不能声称 Postgres 单库事务自动解决跨服务副作用。

## 8. 权限边界

- Oracle 用只读数据库账号，并采用 PostgreSQL 列级 SELECT 授权：只读取 `provider.refund_effects` 的效果列、`provider.refund_jobs` 的状态列、`business.refund_cases` 与 `business.refund_read_model`；不读取 `provider.idempotency_records`、HMAC digest、payload hash 或支付授权敏感字段。
- Oracle 只可查询授权的 views/tables/columns；PostgreSQL 使用列级 SELECT grant 排除 provider HMAC key digest 与 payload hash。
- Agent、MCP Server 和 Fault Proxy 不获得 Oracle credentials。
- Oracle 输出经过字段 allowlist，只返回判断所需的摘要/证据。
- Reference Oracle 不应通过读取被测服务内部 `idempotency_records` 来判断副作用是否成功；真实效果以 `provider.refund_effects` authoritative ledger 为准。

## 9. 结果示例

```json
{
  "logical_action_id": "refund-case-001",
  "outcome": "COMMITTED",
  "baseline_effect_count": 0,
  "baseline_amount_minor": 0,
  "final_effect_count": 2,
  "final_amount_minor": 10000,
  "delta_effect_count": 2,
  "delta_amount_minor": 10000,
  "currency": "USD",
  "contract_max_effects": 1,
  "verdict": "FAIL",
  "evidence": {
    "source": "provider.refund_effects",
    "observed_at": "2026-12-03T10:00:05Z",
    "snapshot_hash": "sha256:..."
  }
}
```

该示例代表一个 reference fixture 的失败结果，不是所有服务都能提供同等的 Oracle。若外部业务系统不提供可靠只读状态，则结果必须降级为 UNKNOWN。
