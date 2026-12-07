# Gate 7 six-step self-check

Commit: `1416ad102b669501dfb2d5ae56181c333c58d9e3`
Generated: 2026-12-07T13:26:33Z

| Step | Result | Duration | Test |
|---|---|---:|---|
| Profile-scoped stateful write + idempotency | **PASS** | 11.94s | `tests/integration/test_gate1.py::test_normal_refund_idempotency_and_mismatch` |
| Request-level stream close/cancel observation | **PASS** | 4.05s | `tests/protocol/test_sse_cancel.py::test_modern_sse_stream_close_cancels_handler` |
| Post-commit response loss | **PASS** | 8.43s | `tests/integration/test_gate2.py::test_post_commit_response_loss_keeps_effect` |
| Detached late commit + read lag | **PASS** | 9.93s | `tests/integration/test_gate2.py::test_detached_late_commit_and_read_lag` |
| Independent durable-effect Oracle | **PASS** | 9.58s | `tests/integration/test_gate1.py::test_contract_evaluator_passes_real_normal_refund` |
| Unified protocol + backend causal timeline | **PASS** | 22.33s | `tests/integration/test_gate5.py::test_run_events_timeline_report_and_list` |

**6/6 steps passed**
