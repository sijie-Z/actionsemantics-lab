# v0.1.0 release readiness — 2026-12-04

**Status:** P1 implementation complete; final `v0.1.0` tag/release is **pending owner
confirmation**. `main` remains at the RC release; `develop` contains the post-RC
work.

## Current branch state

- `main`: `2ea6f46` / tag `v0.1.0-rc.1` (pre-release)
- `develop`: `f31e0cc` (after PR #28; sync again before release if needed)
- Required checks: `lint,typecheck,test,integration,contract,compose,node,supply-chain,real-stack`
- CodeQL default setup covers `actions`, `python`, `javascript-typescript`;
  open alerts 0.

## P1 completion

| Item | Status | Evidence |
|---|---|---|
| FR-044 / ASL-0405 Oracle adapter | DONE | `_GATE_EVIDENCE/oracle_adapter.md`; PR #24 |
| FR-071 / ASL-0502 real LLM adapter | DONE (mocked; no paid call) | `_GATE_EVIDENCE/llm_adapter.md`; PR #25 |
| FR-054 OTel non-identity | DONE | `_GATE_EVIDENCE/otel_legacy.md`; PR #26 |
| ASL-0204 legacy compatibility | DONE (proxy GET back-channel limitation) | `_GATE_EVIDENCE/otel_legacy.md`; PR #26 |
| FR-028 wall-clock concurrency | DONE | `_GATE_EVIDENCE/concurrent_attempts.md`; PR #27 |
| FR-028 partial-commit crash | DONE (worker simulation) | `_GATE_EVIDENCE/partial_commit.md`; PR #28 |
| FR-003 / ASL-0006 target metadata | DONE | `_GATE_EVIDENCE/target_metadata.md`; PR #21 |
| FR-068 / ASL-0902 static demo | DONE | `_GATE_EVIDENCE/static_demo.md`; PR #23 |
| FR-072 / ASL-0703 Reliability Matrix | DONE | `_GATE_EVIDENCE/reliability_matrix.md`; PR #17 |
| FR-026 / ASL-0306 duplicate delivery | DONE | `_GATE_EVIDENCE/duplicate_attempts.md`; PR #19 |

## Verification snapshot

```text
uv run pytest -m integration -q
62 passed in 38.40s

uv run pytest -m "unit or protocol" -q
90 passed in 46.11s

pnpm --filter @asl/web test
17 passed

GitHub Actions PR #24/#25/#26/#27/#28
9/9 required checks green
```

## Remaining decisions / limitations

- Final `v0.1.0` tag and GitHub release require owner confirmation.
- Real LLM lane has no live paid provider run; only mocked tests.
- Partial-commit crash is simulated at the worker boundary, not a real process
  kill; reconciliation/auto-retry is not implemented.
- Oracle `run_id` is scope metadata only; DB filtering uses case + order_id.
- Legacy proxy does not implement GET back-channel/DELETE termination (405).
- Open design questions are tracked in
  `_orchestrate/06_Post-RC_Open_Questions_GPT.md`.
