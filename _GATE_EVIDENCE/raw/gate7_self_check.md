# Gate 7 six-step self-check

Commit: `573ea8be4142599c8b324f74c613fba218a491a4`
Generated: 2026-12-07T12:18:06Z

| Step | Result | Duration | Test |
|---|---|---:|---|
| Profile-scoped stateful write + idempotency | **PASS** | 26.69s | `tests/integration/test_gate1.py::test_normal_refund_idempotency_and_mismatch` |
| Request-level stream close/cancel observation | **PASS** | 4.94s | `tests/protocol/test_sse_cancel.py::test_modern_sse_stream_close_cancels_handler` |
| Post-commit response loss | **PASS** | 50.85s | `tests/integration/test_gate2.py::test_post_commit_response_loss_keeps_effect` |
| Detached late commit + read lag | **PASS** | 125.27s | `tests/integration/test_gate2.py::test_detached_late_commit_and_read_lag` |
| Independent durable-effect Oracle | **PASS** | 23.14s | `tests/integration/test_gate1.py::test_contract_evaluator_passes_real_normal_refund` |
| Unified protocol + backend causal timeline | **PASS** | 68.05s | `tests/integration/test_gate5.py::test_run_events_timeline_report_and_list` |

**6/6 steps passed**
