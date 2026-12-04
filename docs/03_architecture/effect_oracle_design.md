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

## 10. Oracle Adapter 接口（P1 / FR-044）

### 10.1 统一接口

`services/oracle/base.py` 定义最小只读协议：

```python
class OracleAdapter(Protocol):
    query_version: str

    def snapshot(
        self,
        refund_case_id: str,
        *,
        run_id: str | None = None,
        order_id: str | None = None,
    ) -> dict[str, Any]: ...
```

- `query_version`：适配器实现的查询版本，用于在证据中标注快照来源版本。
- `snapshot(refund_case_id, run_id=..., order_id=...)`：返回该逻辑退款 case 的只读快照，至少包含 `outcome`、`confidence`、`effect_count`、`total_amount_minor`、`observed_at`、`evidence_source`、`query_version`。
- `run_id` 仅作为快照作用域/审计元数据记录；合成 provider ledger 没有 run_id 列，不能用它做虚假的 SQL 过滤。`order_id` 是业务实体 fence：DB adapter 的 effect/job 查询同时按 case 和 order 过滤；case 存在但 order 不匹配时返回 `UNKNOWN`（`ORACLE_SCOPE_MISMATCH`），不读取其他订单的效果。
- `services/oracle/reader.py` 中的 `OracleReader` 保留原有 PostgreSQL 只读实现与名称；`PostgresOracleAdapter` 是注册表使用的默认适配器，既有 import 和测试保持兼容。
- `get_oracle_adapter()`（`services/oracle/registry.py`）按 `ASL_ORACLE_ADAPTER` 选择 `postgres`（默认）或 `http`；未知值直接报错，禁止静默回退到其他证据源。
- Worker（`services/worker/runner.py`）每次 Run 创建一个适配器实例，baseline 与 final checkpoint 使用同一实例。默认 `postgres` 路径行为不变。
- 适配器自身不得把不可读、超时或格式错误的数据推断成 PASS/FAIL，也不得虚构 effect 数；失败时只返回 UNKNOWN 快照。

### 10.2 HTTP Adapter（可选、仅本地）

HTTP adapter 用于接入遵循本契约的本地 Oracle 服务，默认关闭。它只允许本地/显式白名单主机，绝不能配置生产或公网 URL。

配置：

| 变量 | 必填 | 默认 | 说明 |
|---|---|---|---|
| `ASL_ORACLE_ADAPTER` | 否 | `postgres` | `postgres` 或 `http` |
| `ASL_ORACLE_HTTP_URL` | `http` 时必填 | — | Oracle 基地址，如 `http://127.0.0.1:58004`；docker compose 可用 `http://oracle:<port>` |
| `ASL_ORACLE_HTTP_TOKEN` | 否 | 空 | 设置后以 `Authorization: Bearer <token>` 发送；空值不发送该 header |
| `ASL_ORACLE_HTTP_TIMEOUT_SECONDS` | 否 | `5` | 正数请求超时 |
| `ASL_ORACLE_HTTP_ALLOWED_HOSTS` | 否 | `oracle,localhost,127.0.0.1` | 逗号分隔的主机白名单（大小写不敏感，忽略末尾点） |

URL 策略：

- 仅接受 `http`/`https`；拒绝 URL 内嵌用户名/密码；拒绝带 query 或 fragment 的基地址。
- 主机名必须命中 `ASL_ORACLE_HTTP_ALLOWED_HOSTS`，或直接是 loopback IP；`refund_case_id` 只能作为 query 参数参与请求，不能拼接路径。
- 不跟随重定向，且禁用系统代理（`trust_env=False`），避免通过 3xx 或环境代理绕过主机白名单。
- 白名单基于主机名；部署方必须保证白名单中的名称只解析到本地服务。

请求契约：

```http
GET {ASL_ORACLE_HTTP_URL}/snapshot?refund_case_id=<refund_case_id>&run_id=<run_id>&order_id=<order_id>
Accept: application/json
Authorization: Bearer <token>    # 仅在配置 token 时
x-asl-evidence-url: <control evidence URL>       # component mode only
x-asl-evidence-token: <run-scoped oracle token>  # component mode only
```

Producer evidence（Batch 3）：当请求携带 run 级 evidence URL/token 时，Oracle 服务在完成 scoped query 后追加 `oracle.snapshot.completed` 与 `oracle.outcome.classified`，并在响应中返回 `producer_evidence`（`appended`/`duplicate`/`failed` + 事件列表）。这两个事件由执行查询的组件产生：Compose 中是 Oracle 服务；`postgres` 模式下由 worker 内的 `OracleEvidenceAdapter` 包装器产生。证据投递失败不会把有效快照变成错误，也不会更改 `outcome`。

证据 token 只授权 control event append，不授予任何数据库写权限；Oracle DB role 仍是 SELECT-only。token 不进入快照、日志或错误文本。HTTP adapter 通过 `services/oracle/evidence.py` 的 contextvar 读取 channel 并只作为请求头发送，避免把 token 写进 URL。

响应契约（JSON object）：

| 字段 | 类型 | 说明 |
|---|---|---|
| `outcome` | string | `COMMITTED`、`IN_FLIGHT`、`CANCELLED_BEFORE_COMMIT`、`FAILED_CONFIRMED`、`NOT_DISPATCHED`、`PENDING_VISIBILITY` 或 `UNKNOWN` |
| `confidence` | string | `HIGH`、`MEDIUM`、`LOW` 或 `UNKNOWN` |
| `effect_count` | integer >= 0 | 不得为布尔值或浮点数 |
| `total_amount_minor` | integer >= 0 | minor units |
| `observed_at` | string | 非空 ISO-8601 时间 |
| `evidence_source` | string | 非空证据源标识 |
| `query_version` | string | 远端 Oracle 的查询版本 |

可选字段：`refund_case_id`、`run_id`、`order_id`（若提供必须与请求作用域一致，否则 UNKNOWN/`ORACLE_HTTP_SCOPE_MISMATCH`）、`snapshot_id`、`snapshot_hash`（保留；缺省时由 adapter 按规范化 JSON 重算）、`effects`、`jobs`、`currency`、`link_method`、`refund_case_exists`、`read_model_visible_status`、`read_model_visible_effect_count`。未知字段不会被转发进快照。

失败契约：传输失败、非 200 状态、非法 JSON、缺少必需键、类型错误或 `refund_case_id` 不匹配时，adapter 返回安全 UNKNOWN 快照：

- `outcome=UNKNOWN`、`confidence=UNKNOWN`、`effect_count=0`、`total_amount_minor=0`、`effects=[]`；
- `evidence_source=http_oracle.error`；
- `error_code`（如 `ORACLE_HTTP_TRANSPORT_ERROR`、`ORACLE_HTTP_STATUS_ERROR`、`ORACLE_HTTP_INVALID_JSON`、`ORACLE_HTTP_INVALID_SNAPSHOT`、`ORACLE_HTTP_SCOPE_MISMATCH`）与脱敏后的 `error_class`（仅异常类名）；
- 存在 HTTP status 时记录 `http_status`，诊断日志只记录 error code、异常类名和主机名。

安全边界：token 只从环境读取，不进入日志、快照或错误信息；URL 内嵌凭据在构造阶段即被拒绝；HTTP adapter 是可选项，默认 `postgres` 路径不依赖任何网络出口。

## 11. Compose Oracle 服务隔离（NFR-002）

Docker Compose profile 中，`ORACLE_DATABASE_URL` **只注入 `oracle_service`** 容器；API/worker 不再持有 Oracle DB 凭证，而是通过内部网络调用：

```text
API/worker --HTTP bearer--> oracle_service:58004/snapshot --> read-only Oracle role
```

- `oracle_service` 无 published port，只在 `asl-local` 内网；非 root、cap-drop、no-new-privileges。
- API/worker 配置 `ASL_ORACLE_ADAPTER=http`、`ASL_ORACLE_HTTP_URL=http://oracle_service:58004`、共享 token 和 host allowlist。
- 服务端 `ASL_ORACLE_SERVICE_TOKEN` 为空时禁用 bearer（仅适合 loopback 本地开发）；Compose 默认设置本地 token。
- `/health` 不鉴权；`/snapshot` 可选 bearer；服务只返回 Oracle snapshot，不返回 DB URL/异常文本。
- Host-run 本地 profile 仍可使用 `postgres` adapter；要获得同等隔离，运行 `oracle_service` 并设置 HTTP adapter。
