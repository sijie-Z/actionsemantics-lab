# Gate 5 — Product end-to-end (backend slice) evidence

**Commit:** `0e771411c9b93136b4bff20e76b872304fe8c8eb` (`feat(g5): add Control API, scripted run pipeline, timeline and reports`)
**Date:** 2026-12-03
**Environment:** PostgreSQL 17.6 container, Python 3.12.8, FastAPI, Windows 11.

---

## 1. Reproduce

```bash
docker compose -f infra/compose.dev.yml up -d postgres
export MIGRATION_DATABASE_URL='postgresql+psycopg://asl_bootstrap:local-only-change-me@127.0.0.1:55432/actionsemantics'
export DATABASE_URL='postgresql+psycopg://asl_control_login:local-control-only-change-me@127.0.0.1:55432/actionsemantics'
uv run pytest tests/integration/test_gate5.py tests/unit/test_gate5_report.py -v
```

Raw output: `_GATE_EVIDENCE/raw/gate5_pytest.txt`. Full suite: **44 passed**.

---

## 2. Acceptance checklist

| Gate 5 item | Result | Evidence |
|---|---|---|
| Create project/target/contract/scenario | PASS (API) | `test_auth_health_docs_and_crud`; all four POSTs + GET scenario |
| Start a scripted run through Worker | PASS | `POST /runs` → 202; Worker completes; run result PASS |
| UI shows run lifecycle and live/near-live events | **NOT DONE** | No Next.js UI/BFF yet; API provides lifecycle/events |
| Three-lane timeline | PASS (API) | `/runs/{id}/timeline`; Agent 1, MCP 1, Backend 2 in test |
| Reliability report shows verdict + effect count | PASS | `/report` JSON validates `report.schema.json`; final_effect_count=1 |
| Replay in fresh registered sandbox | PARTIAL | Replay creates a new run and records `replay_of_run_id`; fresh-state reset/lease not implemented. Test replay produces duplicate effects → FAIL, never a silent PASS |
| HTML/JSON/JUnit export | PASS | HTML CSP + attachment; JSON schema; JUnit parses with `tests=1` |
| `GET /runs` list used by run list view | PARTIAL | API + filter test; no UI |
| UNKNOWN never rendered as PASS | PASS | unit tests: HTML UNKNOWN has no PASS; JUnit UNKNOWN is `<skipped>` |

Additional security/behavior:

- `/health` is unauthenticated and contains no secrets.
- Missing/invalid bearer → 401; `/docs`, `/redoc`, `/openapi.json` are disabled.
- Non-local target (`example.com`) → 400; contract version conflict → 409.
- Terminal run cancel → 409.
- No Oracle credentials or bearer token are exposed in report/HTML responses.

---

## 3. What was implemented

- `services/api/app.py`: FastAPI `/api/v1` (bearer dependency), project/target/contract/scenario CRUD, run create/list/get/cancel, events, timeline, report, replay.
- `services/api/repository.py`: control-plane SQL, immutable contract versions, scenario hash, run/event/snapshot reads.
- `services/api/reporting.py`: JSON/HTML/JUnit; HTML escapes untrusted values and sets CSP/X-Frame-Options.
- `services/worker/runner.py`: `execute_scripted_refund` for API-created runs; finalizes ERROR on transport/MCP failure.
- `tests/integration/test_gate5.py`: 2 end-to-end tests; `tests/unit/test_gate5_report.py`: 2 UNKNOWN-rendering tests.

---

## 4. Limitations / deferred

- **No browser UI, Next.js BFF, session cookie or CSRF yet.** Gate 5's UI clauses are not met; Gate 6 browser security cannot be assessed. Tracked in OPEN_QUESTIONS.
- **Replay does not reset a fresh registered sandbox.** It creates a new run against the same approved target and records `replay_of_run_id`; the test intentionally shows duplicate effects → FAIL. This is not Gate 5-complete.
- No event SSE/live push; `GET /events` is polling JSON. UI near-live stream is deferred.
- No executable Pytest regression-case export; only JUnit XML.
- Contract evaluator is not wired into `report.result`; Worker uses effect-count expectation from the scenario. Evaluator is Gate 3/4 code and should be integrated next.
- API bearer auth has no rate limiting; BFF session/CSRF and Host/Origin/Fetch-Metadata checks are Gate 6.
- No LLM lane (P1, not a Gate condition).
- Single in-process background task; no worker lease/crash recovery.
