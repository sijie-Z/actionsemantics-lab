# Gate 7 six-step self-check

Commit: `b48037f19e45f41a94f62fcc1c48894a3c1e390b`
Generated: 2026-12-03T12:28:19Z

| Step | Result | Duration | Test |
|---|---|---:|---|
| Profile-scoped stateful write + idempotency | **PASS** | 15.34s | `tests/integration/test_gate1.py::test_normal_refund_idempotency_and_mismatch` |
| Request-level stream close/cancel observation | **PASS** | 5.82s | `tests/protocol/test_sse_cancel.py::test_modern_sse_stream_close_cancels_handler` |
| Post-commit response loss | **PASS** | 10.91s | `tests/integration/test_gate2.py::test_post_commit_response_loss_keeps_effect` |
| Detached late commit + read lag | **PASS** | 14.21s | `tests/integration/test_gate2.py::test_detached_late_commit_and_read_lag` |
| Independent durable-effect Oracle | **PASS** | 9.71s | `tests/integration/test_gate1.py::test_contract_evaluator_passes_real_normal_refund` |
| Unified protocol + backend causal timeline | **PASS** | 17.39s | `tests/integration/test_gate5.py::test_run_events_timeline_report_and_list` |

**6/6 steps passed**
