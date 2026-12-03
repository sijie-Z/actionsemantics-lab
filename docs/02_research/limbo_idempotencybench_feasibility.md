# LIMBO / IdempotencyBench feasibility — 2026-12-03

## IdempotencyBench

- Repository: https://github.com/gssanjana4/idempotencybench
- HEAD: `8d1c19c614f395e76749bdbb5cbb72f3f5175f28` (shallow clone; date not read from local history)
- License: code MIT; task data/transcripts CC BY 4.0
- Local run: **feasible without API keys** (scripted harness)

Commands and actual results in the isolated clone:

```bash
python -I run_tests.py
# Ran 46 tests in 5.651s — OK
PYTHONPATH=src python src/harness.py
# 320 tasks -> results/summary.csv
# 180 rows across 4 failure modes -> results/summary_by_failure.csv
```

Selected IVR cells (naive agent; 320 tasks; success 1.0 unless noted):

| Failure | Retry | Mitigation | IVR |
|---|---|---|---|
| timeout_after_commit | tool_retry | none | 1.0 |
| timeout_after_commit | tool_retry | idem_keys | 0.0 |
| timeout_after_commit | agent_retry | idem_keys | **1.0** |
| timeout_after_commit | agent_retry | runtime_receipts | 0.0 |
| timeout_before_commit | any | any | 0.0 |
| error_500_after_commit | tool_retry | idem_keys | 0.0 |
| error_500_after_commit | agent_retry | idem_keys | **1.0** |

Interpretation: a stable key helps transport retries, but an agent that mints a
fresh key or retries at the agent layer can still duplicate. This is consistent
with ActionSemantics Lab's contract/key-scope stance and its refusal to let the
Proxy inject keys.

Not run: real-model `--fable5` / any LLM pilot (needs `ANTHROPIC_API_KEY` and
budget). No changes were made outside the clone; `results/` is generated in the
clone.

## LIMBO

- Paper: arXiv:2609.29095, Jiapeng Li, 24 Sep 2026 — "Where Does Exactly-Once
  Live? Model, Harness, and Tool-Contract Effects on Duplicate Side Effects in
  LLM Agents".
- The abstract describes a deterministic six-service sandbox, 12 fault modes,
  25,930 episodes, nine models and three harnesses; it proves verification-only
  policies cannot guarantee exactly-once under late commits.
- **No public code/data/harness link is listed** on the arXiv page. The paper is
  not runnable from this environment; record as **not assessed**.

## Implication for Gate 7 / release

IdempotencyBench is a research benchmark for IVR, not an MCP lifecycle test
workbench: it has no request-level SSE close/cancel observation, no MCP
protocol/client matrix, no read-model lag with a unified protocol/backend
timeline. It is a useful external validity check for the contract/key-scope
claims; it is not a direct competitor for the Gate 7 six-step workflow.

LIMBO remains a research baseline; do not claim a win over it until a public
harness is available.
