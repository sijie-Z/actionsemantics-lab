# Optional real LLM adapter evidence — FR-071 / ASL-0502

**Branch:** `feature/llm-adapter`
**Commit:** `83f00bb feat(agent): add optional real LLM adapter` (integrated with multi-attempt/Oracle changes)
**Date:** 2026-12-04

## What was added

- `services/agent/llm.py`: one controlled Anthropic Messages API adapter:
  - one forced `issue_refund` tool;
  - prompt version `refund-issue-tool-v1` and tool-schema SHA-256 recorded;
  - server-side `ANTHROPIC_API_KEY` only, never repr/log/event/report;
  - `ASL_LLM_MODEL`, finite positive `ASL_LLM_COST_BUDGET_USD`,
    `ASL_LLM_TIMEOUT_SECONDS`, `ASL_LLM_MAX_TOKENS`, optional pricing env;
  - scope validation requires exact `refund_case_id`, `order_id`,
    `provider_payment_id`, `amount_minor`, `currency`;
  - records provider, response model id/version, usage, estimated cost, stop
    reason and final redacted claim.
- `services/worker/llm_runner.py`: model decision happens before any MCP call.
  Valid decisions delegate to the existing scripted/MCP runner with
  `tool_arguments` and `agent_metadata`; invalid/absent decisions create no MCP
  call and end `UNKNOWN`/`ERROR`, never PASS/FAIL.
- API accepts `agent_profile.adapter="llm"` only when the server env resolves
  completely; otherwise 422 `LLM agent adapter is not configured`. Model fields
  and LLM config snapshot are persisted. Scripted behavior is unchanged.
- Replay of an LLM run selects the LLM lane when configured.
- New event types `agent.model.decision` / `agent.model.error` added to the
  event catalog/schema.
- `.env.example` documents all LLM variables with a blank key and finite budget.

## Verification

```text
uv run pytest tests/unit/test_llm_adapter.py tests/unit/test_llm_runner.py tests/integration/test_llm_api.py -q
15 passed in 1.99s

uv run pytest -m "unit or protocol" -q
85 passed in 47.22s

uv run pytest -m integration -q
57 passed in 45.39s

uv run ruff check .
All checks passed!

uv run mypy services tests
Success: no issues found in 60 source files
```

**No real paid API call was made.** Adapter tests use `httpx2.MockTransport`; the
API test rejects LLM only when configuration is absent. The LLM lane is not a
required CI check.

GitHub Actions PR #25: 9/9 required checks green, including `real-stack` and
`Analyze (javascript-typescript)`.

## Limitations

- No live provider call/experiment was executed; model behavior is not observed
  in this iteration.
- The adapter is a single-turn forced tool call, not a general agent runtime.
- `control.runs.model_version` stores the declared profile version; the actual
  response model id/version is recorded in `agent.model.decision`.
- Cost estimates default to zero unless pricing env is configured; the budget is
  still a finite hard cap and max token cost is preflighted.
- LLM replay may incur paid API cost; it restores the recorded model,
  sampling limits, pricing and budget from the source snapshot, requires only
  `ANTHROPIC_API_KEY`, and pins the recorded base URL to the configured
  `ASL_LLM_BASE_URL` (ADR-005).
