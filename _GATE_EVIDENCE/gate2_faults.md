# Gate 2 — Fault reproducibility evidence

**Commit:** `d56d66553662fcd4c079ba161154ebeca997ae87` (`feat(g2): add protocol-aware proxy and deterministic transport faults`)
**Date:** 2026-12-03
**Environment:** PostgreSQL 17.6 container, Python 3.12.8, psycopg 3.3.9, Windows 11 / Docker Desktop.

---

## 1. Reproduce

```bash
docker compose -f infra/compose.dev.yml up -d postgres
export MIGRATION_DATABASE_URL='postgresql+psycopg://asl_bootstrap:local-only-change-me@127.0.0.1:55432/actionsemantics'
uv run pytest -m integration -v
```

Raw output: `_GATE_EVIDENCE/raw/gate2_pytest.txt` (8 Gate 2 tests at the original run; a ninth `Mcp-Param` test was added later and passes in the current 44-test suite).

---

## 2. Acceptance checklist

| Gate 2 item | Result | Evidence |
|---|---|---|
| Modern Header/Body strict validation; missing/mismatch rejected with 400/-32020 before forwarding | PASS | `test_header_body_mismatch_rejected_before_upstream`; body `tools/call` + header `Mcp-Method: tools/list` → 400/-32020; Oracle effect_count 0 |
| `Mcp-Param-*` decoded and compared with JSON-RPC parameters | PASS | `test_mcp_param_mismatch_rejected_before_upstream`; `Mcp-Param-Amount-Minor: 4000` vs amount_minor 5000 → 400/-32020; zero effects |
| Before-forward drop results in zero effects | PASS | `test_before_forward_drop_has_zero_effects`; proxy 503; Oracle effect_count 0 |
| Post-commit response loss shows effect committed, caller response absent | PASS | `test_post_commit_response_loss_keeps_effect`; proxy returns 504 after upstream finished; Oracle effect_count 1, outcome COMMITTED |
| Detached late commit completes after client-facing timeout | PASS | `test_detached_late_commit_and_read_lag`; Payment Simulator returns ACCEPTED; Oracle immediately IN_FLIGHT/0 effects, later COMMITTED/1 effect |
| Cancellation before commit is observed by the fixture server and stops the operation | PASS (provider-operation layer) | `test_cancel_before_commit`; cancel sets `CANCELLED_BEFORE_COMMIT`; Oracle 0 effects after the delayed-commit window |
| Same fault seed reproduces the same scheduler plan 10/10 | PASS | `test_scheduler_same_seed_ten_times`; identical fingerprint and firing order across 10 iterations |
| Actual wall-clock time may vary; report scheduled vs actual | PASS (scope) | Tests do not assert exact wall-clock; detached commit uses documented delays; scheduled/fired timestamps remain a Gate 3/4 reporting item |
| Fault IDs namespaced; event-gated faults declare `max_fires`/attempt cardinality | PASS (schema/scheduler) | `DeterministicScheduler` rejects duplicate IDs / `max_fires<1`; frozen schema enforces PM-F/SC-F/FC prefixes |

Additional covered behavior:

- proxy client timeout after upstream acceptance (`test_client_timeout_after_upstream_commit`) → 504 to client, Oracle still 1 effect.
- legacy 2025-11-25 client through the same proxy (`test_legacy_client_through_proxy`).
- modern request-scoped SSE still streams through the proxy (Gate 0 tests, unchanged).
- read-model lag: effect commits before the projection becomes visible; projection eventually reaches 1 effect / 5000 minor units.

---

## 3. What was implemented

- `services/proxy/app.py`:
  - `POST /mcp` forwarding and SSE streaming without buffering;
  - modern `Accept`, `MCP-Protocol-Version`, `Mcp-Method`, `Mcp-Name`, `Mcp-Param-*` validation, Base64 sentinel decoding, 400/-32020 rejection before upstream;
  - proxy-layer faults: `drop_before_forward`, `return_timeout_to_client`, `drop_response_after_commit`;
  - method-scoped faults (`params.method`) so MCP discovery/initialization is not accidentally dropped;
  - event/metric observations for first byte, completion, client disconnect, upstream abort attempt, response drop.
- `services/payment_simulator/app.py`:
  - `commit_mode=detached` with `commit_delay_ms`;
  - `read_model_delay_ms` for eventual visibility;
  - `POST /internal/refunds/{operation_id}/cancel` → `CANCELLED_BEFORE_COMMIT`;
  - detached commit checks job state under `FOR UPDATE`, so a cancelled job never commits an effect.
- `services/faults/scheduler.py`:
  - deterministic event-gated scheduler, `max_fires`, stable ordering, SHA-256 plan fingerprint.
- `tests/integration/test_gate2.py`: 8 acceptance tests.

---

## 4. Limitations / deferred

- **Cancellation path:** Gate 2 tests cancel at the provider operation layer (fixture server), not by closing a live client SSE stream all the way to the provider. Gate 0 proved client stream close → handler `CancelledError`; a combined transport→provider cancellation test should be added in Gate 5 E2E.
- **10/10** is a scheduler/fingerprint test, not 10 full network runs. A full network 10/10 replay is a Gate 5 benchmark task.
- Proxy supports `POST /mcp` only; the legacy GET back-channel and full routing belong to a later profile.
- Proxy applies one proxy-layer fault per request. Server/backend/read-model faults are owned by their services; no unified scheduler process yet.
- Wall-clock timers are used for detached commit/read lag; a deterministic clock is a Gate 3/4 improvement.
- One PostgreSQL instance; not a physical failure domain.
- `ASL-0306` (duplicate delivery/concurrency, P1) remains open; duplicate-effect behavior is covered by Gate 1 fixtures, not by the Gate 2 scheduler.
