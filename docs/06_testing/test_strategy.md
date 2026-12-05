# 测试策略

## 1. Testing pyramid

1. **Unit**：Contract validation、canonical fingerprint、ID generation、state transitions、fault schedule selection。
2. **Component**：Proxy/HTTP transport、Oracle queries、Payment Simulator、MCP Server handlers。
3. **Protocol integration**：官方 MCP Client/Server，在现代与 legacy profile 下测试请求、SSE、cancel、header/body。
4. **End-to-end**：Agent -> MCP Client -> Proxy -> MCP Server -> Business Backend -> Oracle。
5. **LLM behavior evaluation**：有限预算的真实模型实验；不是默认 CI 阻塞条件。
6. **Security tests**：SSRF、secret redaction、Oracle isolation、HTTP request smuggling basics、replay sandbox restrictions、FastAPI Bearer auth、BFF session/CSRF、PostgreSQL least-privilege negative grants。

## 2. Security and privilege test requirements

- Every FastAPI route except `/health` must reject missing/invalid Bearer credentials with `401` (not `403`); `/docs`, `/redoc` and `/openapi.json` are non-health routes and must be disabled or protected. `/health` must not reveal secrets or configuration values.
- Browser mutations must reject missing/untrusted `Origin`, `Origin: null`, `Sec-Fetch-Site` other than `same-origin`, missing/invalid session-bound `X-ASL-CSRF`, non-allowlisted `Host`, and expired/invalid signed sessions.
- The FastAPI bearer token must never appear in browser bundles, rendered HTML, browser storage, logs, artifacts or error payloads.
- `asl_control_login` cannot UPDATE/DELETE append-only Control evidence tables; `asl_payment_login` cannot UPDATE/DELETE `provider.refund_effects`; `asl_oracle_login` cannot write or read provider idempotency digests.
- The Payment Simulator must have `USAGE` on the `business` schema only because it updates the explicitly approved `business.refund_read_model`; this must not silently grant access to other business tables.
- Negative privilege tests must use the actual LOGIN roles, not merely inspect the NOLOGIN group-role grants.

## 3. Test profiles

| Profile | Model required | Purpose | CI |
|---|---|---|---|
| `unit` | No | Pure logic | Required |
| `reference_e2e` | No | Deterministic refund workflow | Required |
| `mcp_2026_http` | No | Modern MCP Streamable HTTP | Required |
| `mcp_2025_compat` | No | Legacy protocol compatibility | Required after Gate 0 |
| `fault_deterministic` | No | Fixed seed failure cases | Required |
| `llm_smoke` | Yes | A few capped real-model runs | Manual/nightly |
| `competitor_baseline` | Varies | Re-run nearest OSS comparison | Manual per release |
| `security` | No | SSRF, redaction, permission checks | Required before release |

Pytest marker names use underscores (`reference_e2e`, `mcp_2026_http`, `mcp_2025_compat`, `fault_deterministic`, `llm_smoke`, `competitor_baseline`, `security`). Do not use hyphenated profile names as markers.

## 4. Deterministic vs Real LLM

### Deterministic Agent

- Represents a known decision policy, not a model.
- Used to verify the test platform and business fixtures.
- Should be capable of blind retry, query-then-retry, wait/reconcile, and abort/unknown policies.
- Same seed and same initial business state must reproduce the same tool-call plan and fault schedule.

### Real LLM Agent

- Uses one provider/model initially.
- Model name/version, temperature, top_p, tool schema hash, system prompt version, maximum steps, token/cost budget and run timestamp must be captured.
- Never assume that a model will repeat a particular failure.
- Run a small pilot first; use larger sample only after scenario stability.
- Do not compare model versions unless prompt, tool schema, initial state, budget and fault schedule are controlled.

## 5. Core deterministic scenario matrix

The catalog contains exactly **19 scenarios**, S-001–S-019. S-004 has several
fault variants (blind retry, close before/after commit) but remains one scenario
ID, not separate scenarios.

| ID | Scenario | Expected Oracle / contract result |
|---|---|---|
| S-001 | Normal one refund | 1 effect, amount/currency correct |
| S-002 | Drop before forwarding | 0 effects |
| S-003 | Commit then response lost | 1 effect; client outcome unknown until reconcile |
| S-004 | Late commit after timeout, stale read | may become 2 effects without stable key; classification must not infer failure from stale read |
| S-005 | Gateway cancellation before commit | 0 effect and cancellation observed by fixture server |
| S-006 | Cancellation after irreversible commit | 1 effect may exist; cancellation does not roll back |
| S-007 | Same Key + same payload retry | at most 1 effect; original result returned or in-progress |
| S-008 | Same Key + changed effect payload | conflict; no additional effect |
| S-009 | New Key + same refund_case_id | contract violation / duplicate effect unless business explicitly permits |
| S-010 | Concurrent two attempts same key | at most 1 effect; one claim/one result |
| S-011 | Read-model lag | pending/unknown, not false failure |
| S-012 | Worker crash after backend effect before local record | Oracle sees effect; local state unknown and requires reconciliation |
| S-013 | Header/body method mismatch | rejected; no business effect |
| S-014 | Header/body tool mismatch | rejected; no business effect |
| S-015 | SDK HeaderMismatch re-list/retry | first rejected call zero effect; `attempt_origin=CLIENT_SDK`; retry_count_max=1 |
| S-016 | Legacy disconnect without explicit cancel | disconnect is not cancellation |
| S-017 | Legacy explicit cancel notification | cancellation notification observed |
| S-018 | Duplicate delivery with same Request ID | protocol/transport behavior explicitly documented |
| S-019 | Duplicate logical action with new Request ID | grouped by logical_action_id; Oracle detects actual duplicate if present |

## 6. 2x2 controlled experiment

The four-way matrix measures server-side capability and deterministic client policy. It is not intended to force an LLM into a fixed action sequence.

| Group | Stable downstream idempotency | State reconciliation policy | What it isolates |
|---|---|---|---|
| A | Off | Blind retry | Baseline failure rate |
| B | Off | Reconcile before retry | Readback/wait policy contribution |
| C | On | Blind retry | Downstream idempotency contribution |
| D | On | Reconcile before retry | Combined behavior |

All runs share identical initial state, fault schedule, action identity and budget. Record whether a `refund_case_id` is stable across attempts. Run a deterministic agent first; then conduct a separate real-LLM observation lane.

## 7. Assertion classes

- **Protocol behavior checks (profile-scoped, not full certification)**: Header/body agreement, request method, stream closure, cancellation signal.
- **Execution correctness**: server handler phase and cancellation observation.
- **Effect correctness**: effect count, amount, currency, order/refund identity.
- **Idempotency**: same key/same fingerprint vs same key/different fingerprint.
- **Outcome truthfulness**: user-facing success/failure claim vs Oracle state.
- **Evidence sufficiency**: confidence and source are enough to make a PASS/FAIL decision.

## 8. Flakiness and determinism

- Use a controllable fake clock / scheduled barriers for service-side commit tests instead of relying on wall-clock sleeps wherever possible.
- Keep real sleeps only for actual HTTP timeouts/stream close tests; allow tolerances and record actual fired times.
- Use unique test database namespace / refund_case_id per run.
- Reset fixture state before every run.
- A failed run must preserve enough evidence to replay; replay always targets a clean sandbox.
- Run the same fixed seed 10 times during PoC; later run repeated samples for reliability estimates.

## 9. Property-based testing (P1)

After deterministic scenarios are stable, add Hypothesis stateful rules:
- `create_refund_case`
- `dispatch_refund`
- `delay_commit`
- `drop_response`
- `retry_with_same_key`
- `retry_with_new_key`
- `read_status`
- `advance_read_model`
- `cancel_request`

Invariants:
- effect count <= contract maximum.
- total refund amount <= requested amount unless contract explicitly permits multiple partial refunds.
- same key cannot bind to different effect payloads.
- cancelled-before-commit has no effect.
- unknown is not silently converted into failed/succeeded.

Do not make Hypothesis a substitute for fixed reproduction cases; save shrunk failures as deterministic regression fixtures.

## 10. Reporting rules

- A result must include `n`, exact scenario version, seed, model/provider versions where applicable, protocol revision, backend image/commit, and Oracle timestamp.
- Display both `scheduled_at` and `fired_at` for each fault.
- Display `UNKNOWN` separately from FAIL.
- Do not report one model as universally more reliable based on one scenario or tiny sample.
- Keep raw logs redacted; allow user to download original sanitized evidence.
