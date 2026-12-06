# Gate 0 — Protocol and SDK feasibility evidence

**Branch:** `feature/ASL-G0-001-gate0-protocol`
**Base commit:** `910c093` (`docs: apply 2026-12-03 contract freeze`)
**Scaffold commit:** `de55773` (`chore(g0): scaffold python/node workspaces and ci skeleton`)
**Implementation/evidence commit:** `5414a3a65b9ad7d1657fd61d9f8a121e018480ca` (`test(g0): prove sdk, sse cancellation and transparent proxy spike`). The follow-up review-fix commit is recorded in `_orchestrate/_reports/ASL-G0-001_executor.md`.
**Independent review:** `_orchestrate/_reports/ASL-G0-001_review.md`.
**Status:** Executor evidence complete. Gate 0 is **not** claimed as verified here; supervisor re-run is required by `GATE_MAP.md` §7.

All outputs below were produced by real commands on this machine on 2026-12-03 (UTC). Raw command output is stored under `_GATE_EVIDENCE/raw/`.

---

## 1. Environment and exact pin

Source: `_GATE_EVIDENCE/raw/environment.txt`

| Component | Version |
|---|---|
| Python | 3.12.8 |
| uv | 0.12.13 |
| Node | 22.13.1 |
| pnpm | 10.15.1 |
| mcp | **2.3.0** |
| mcp-types | 2.3.0 |
| httpx2 | 2.17.0 (constraint `>=2.10.0,<3`) |
| httpcore2 | 2.17.0 |
| uvicorn | 0.55.0 (constraint `>=0.30`) |
| starlette | 1.10.0 (transitive via mcp) |
| pytest / pytest-asyncio | 9.2.0 / 1.5.0 |
| ruff / mypy | 0.17.6 / 2.4.1 |

`pyproject.toml` pins `mcp==2.3.0`; `uv.lock` is committed. The task book's probe used the globally installed `httpx2==2.16.2`; the project lock resolved `httpx2==2.17.0`, which satisfies the frozen constraint. The exercised paths passed on `2.17.0`; `2.16.2` was not re-run in the project environment.

---

## 2. Reproduce

```bash
uv sync --frozen
uv run ruff check .
uv run ruff format --check .
uv run mypy services tests
uv run pytest -m "protocol" -q
python -I scripts/validate_specs.py
python -I scripts/validate_specs.py --check-manifest
```

Raw files:

| Command | Raw output |
|---|---|
| environment/version dump | `_GATE_EVIDENCE/raw/environment.txt` |
| `pytest tests/protocol/test_sdk_smoke.py -q -s` | `_GATE_EVIDENCE/raw/pytest_sdk_smoke.txt` |
| `pytest tests/protocol/test_raw_capture.py -q -s` | `_GATE_EVIDENCE/raw/raw_http_sse_capture.txt` |
| `pytest tests/protocol/test_sse_cancel.py -q -s` | `_GATE_EVIDENCE/raw/pytest_sse_cancel.txt` |
| `pytest tests/protocol/test_proxy_spike.py -q -s` | `_GATE_EVIDENCE/raw/pytest_proxy_spike.txt` |
| `pytest -m "protocol" -v` | `_GATE_EVIDENCE/raw/pytest_protocol.txt` |
| `ruff check .` | `_GATE_EVIDENCE/raw/ruff_check.txt` |
| `ruff format --check .` | `_GATE_EVIDENCE/raw/ruff_format_check.txt` |
| `mypy services tests` | `_GATE_EVIDENCE/raw/mypy.txt` |
| `python -I scripts/validate_specs.py` | `_GATE_EVIDENCE/raw/validate_specs.txt` |
| `python -I scripts/validate_specs.py --check-manifest` | `_orchestrate/_reports/ASL-G0-001_verify/validate_specs_manifest.txt` (kept outside the repo so writing the log cannot invalidate the manifest it verifies) |

Result: 12 protocol tests passed; ruff check/format and mypy (`services tests`, full scope, no narrowing needed) passed; both static validators passed after the file-discovery fix described in §8.

---

## 3. Protocol versions through the same server

`tests/protocol/test_sdk_smoke.py` uses one shared fixture server built by `services/mcp_fixture/server.py` (`streamable_http_app(json_response=False, stateless_http=False)`):

| Client mode | Negotiated `client.protocol_version` | `list_tools` contains `echo` | `call_tool("echo", {"value":"hi"})` contains `hi` |
|---|---|---|---|
| `mode="auto"` | **2026-07-28** | yes | yes |
| `mode="legacy"` | **2025-11-25** | yes | yes |

This reproduces the task book's known facts on a single app path.

---

## 4. SSE / cancellation matrix

All tests are marked `@pytest.mark.protocol` and use the fixture tool `slow_refund`, which calls `ctx.report_progress(1, 10, "accepted")`, then `asyncio.sleep(30)`, sets `state["cancelled"]=True` on `CancelledError`, and `state["finished"]=True` on normal completion.

| Test | Server config | Client mode | Progress observed | Client call cancelled | Server handler observed cancel |
|---|---|---|---|---|---|
| `test_modern_sse_stream_close_cancels_handler` | `json_response=False`, `stateless_http=False` | auto (2026-07-28) | yes `(1.0, 10.0, "accepted")` | yes | **yes** |
| `test_modern_json_response_does_not_cancel_handler` | `json_response=True`, `stateless_http=False` | auto | **no** | yes | **no** (negative control) |
| `test_legacy_stateful_client_cancel_observes_handler_cancellation` | `json_response=False`, `stateless_http=False` | legacy (2025-11-25) | yes `(1.0, 10.0, "accepted")` | yes | **yes** |
| `test_legacy_stateless_http_does_not_cancel_handler` | `json_response=False`, `stateless_http=True` | legacy | yes (observation) | yes | **no** (negative control) |

Raw ASGI captures from `tests/protocol/test_raw_capture.py`:

Modern request-scoped SSE (`json_response=False`), direct from the fixture server:

```text
POST /mcp status=200
content-type: text/event-stream
body:
event: message
data: {"jsonrpc":"2.0","method":"notifications/progress","params":{"progressToken":2,"progress":1,"total":10,"message":"accepted"}}
```

Modern JSON mode (`json_response=True`) returns `content-type: application/json`, and no `notifications/progress` frame appears in any captured response. Per the acceptance gate, a JSON response is **NOT_APPLICABLE** for request-scoped SSE, never PASS.

Legacy stateful capture also shows `text/event-stream`, the progress notification, and after client cancellation:

```text
event: message
data: {"jsonrpc":"2.0","id":2,"error":{"code":-32800,"message":"Request cancelled"}}
```

Observation: the legacy `stateless_http=True` negative control **did** deliver a progress notification on the request stream, but still did **not** cancel the handler. The frozen requirement only specifies the no-cancellation negative control; progress delivery is recorded as an observation, not used as a pass criterion. Raw observed events are printed to `_GATE_EVIDENCE/raw/pytest_sse_cancel.txt` (`LEGACY STATELESS PROGRESS EVENTS`).

Legacy naming note: frozen `state_model.md` §4.2 says legacy disconnect is not itself cancellation; `notifications/cancelled` is the best-effort signal. The legacy positive test therefore cancels the client call and asserts the observed handler cancellation without claiming that a bare TCP close is the cancel primitive. The raw legacy capture shows the server emitting `-32800 Request cancelled`.

The shutdown traceback visible in `_GATE_EVIDENCE/raw/pytest_sse_cancel.txt` is expected: in the negative controls the handler is intentionally still sleeping, so uvicorn cancels it at teardown after `timeout_graceful_shutdown=2`. Test assertions run before teardown.

---

## 5. Three separate events for the cancellation path

Gate 0 requires the client disconnect, the upstream abort attempt, and the server cancellation observation to be separate events. `tests/protocol/test_proxy_spike.py::test_proxy_records_disconnect_and_abort_attempt_as_separate_events` records:

- **Client disconnect:** `METRICS["client_disconnected"] = True` — the proxy observed the downstream stream close.
- **Upstream abort attempt:** `METRICS["upstream_abort_attempted"] = True` — the proxy closed the upstream response stream in its `finally` block.
- **Server cancellation observation:** fixture `state["cancelled"]` — separate upstream process state.

Observed output:

```text
PROXY OBSERVATION client_disconnected=True upstream_abort_attempted=True upstream_cancelled=True
```

The test asserts the first two events. Upstream cancellation propagation was observed `True` in this run but is **not** a Gate 0 pass/fail requirement; it is recorded as an observation only.

---

## 6. Transparent proxy spike

`services/proxy/spike.py` forwards `POST /mcp` to a configured upstream, streams upstream chunks without buffering, forwards the body byte-for-byte, strips hop-by-hop/framing headers, and records module-level metrics.

Observed metrics from the full `slow_refund` call through the proxy (30 s tool; same run as `_GATE_EVIDENCE/raw/pytest_proxy_spike.txt`):

```text
PROXY METRICS {
  'request_started': 158732.359,
  'first_byte': 158732.375,
  'completed': 158762.406,
  'request_body_sha256': 'ff4b90007066337ede523981572c0906e515bd5564eb652a4d836dd8c35a3bc4',
  'upstream_body_sha256': 'ff4b90007066337ede523981572c0906e515bd5564eb652a4d836dd8c35a3bc4',
  'response_status': 200,
  'response_content_type': 'text/event-stream',
  'client_disconnected': False,
  'upstream_abort_attempted': False,
  'upstream_cancellation_observed': None
}
```

Asserted in tests:

- echo call through the proxy returns the same result;
- `first_byte` exists and is earlier than `completed` (monotonic clocks, 30 s apart);
- `request_body_sha256 == upstream_body_sha256` — the inbound body received by the proxy equals the body sent upstream, proving the proxy did not rewrite JSON-RPC IDs or business parameters. This is an ingress/egress transparency check; it does not independently capture client intent beyond the proxy boundary.
- proxy response status is 200 and content type is `text/event-stream` for the request-scoped SSE call;
- progress notification `(1, 10, "accepted")` arrives through the proxy;
- client-side progress timing is recorded and printed as an observation: `PROXY CLIENT TIMING first_progress=158732.375 completed=158762.421 delta_s=30.046`. The test asserts only that progress arrives before call completion; it does **not** enforce a minimum gap, so a deliberately buffering proxy can also satisfy the ordering (the independent reviewer reproduced `delta_s=0.265`). The implementation is a pass-through `StreamingResponse` by code inspection, and the required Gate 0 metric (`first_byte < completed`) is met; the 30 s gap is observed evidence, not a test-enforced threshold;
- upstream state `finished=True` after normal completion.

Limitations:

- The spike forwards `POST /mcp` only. The legacy GET back-channel is not proxied; Gate 0's proxy test uses the modern `mode="auto"` path. Full method/stream routing belongs to Gate 2.
- Raw captures are ASGI-level response captures (status, headers, exact body chunks), not OS packet captures.

---

## 7. Gate 0 checklist mapping

| Acceptance item (`acceptance_gates.md` Gate 0) | Result | Evidence |
|---|---|---|
| Exact SDK version pinned (`mcp==2.3.0`, or newer verified by ADR) | PASS (pin) | `pyproject.toml`, `uv.lock`, `environment.txt` (`mcp==2.3.0`) |
| Modern `2026-07-28` tool call passes; actual `client.protocol_version` recorded | PASS | `test_sdk_smoke.py`; `pytest_sdk_smoke.txt` |
| Legacy `2025-11-25` client path passes | PASS | `test_sdk_smoke.py`; `pytest_sdk_smoke.txt` |
| Modern request-scoped SSE: `json_response=False`, progress callback wired, `ctx.report_progress()` observed, `Content-Type: text/event-stream`, stream close treated as cancel | PASS | `test_sse_cancel.py`, `test_raw_capture.py`; `raw_http_sse_capture.txt` |
| `json_response=True` negative control recorded (no handler cancellation) | PASS (negative control) | `test_sse_cancel.py`; `pytest_sse_cancel.txt` |
| Client disconnect, upstream abort attempt, server cancellation observation are three separate events | PASS (events recorded separately) | `test_proxy_spike.py`; `PROXY OBSERVATION` line |
| No-fault transparent proxy forwards JSON and SSE incrementally, does not rewrite JSON-RPC ID/business params, records first-byte before completion | PASS (spike scope) | `test_proxy_spike.py`; `PROXY METRICS`; `pytest_proxy_spike.txt` |
| Header/Body strict validation | Not required at Gate 0; deferred to Gate 2 (ASL-0202) | — |

`json_response=True` is recorded as **NOT_APPLICABLE** for request-scoped SSE, never PASS.

---

## 8. Deviations, tooling fixes, and limitations

1. **`httpx2` resolved version.** The task book's probe used global `httpx2==2.16.2`; the lock resolves `2.17.0` within the frozen `<3` constraint. All exercised paths passed.
2. **Static validator file discovery.** `scripts/validate_specs.py::all_files()` originally scanned every file except `.git`, so after `uv sync`/`pnpm install` it parsed `.venv` and `node_modules` and failed on third-party Markdown links and CRLF files. It now ignores dependency/cache directories (`.venv`, `node_modules`, `__pycache__`, pytest/mypy/ruff caches, `.scratch`, build outputs), matched against `path.relative_to(ROOT).parts` so a checkout directory named e.g. `build` cannot make file discovery vacuously empty. This is a tooling fix required to run the frozen validator in an implementation checkout; no frozen contract document was modified.
3. **Ruff scope.** Ruff 0.17 also formats Python fences inside Markdown. `docs/` and `scripts/` are excluded in `[tool.ruff]` so `ruff format --check .` does not rewrite frozen docs (`docs/03_architecture/agent_adapter_spec.md` was the pre-existing target) or the pack validator. Product code (`services`, `tests`, config) is linted and formatted.
4. **`MANIFEST.sha256` regenerated.** The pack manifest describes pack contents; new implementation/evidence files require regeneration for `--check-manifest` to pass. The regenerated manifest excludes dependency/cache directories, matching the validator fix.
5. **Client cancellation method.** For the modern request-scoped path, tests cancel the client call task (Python `asyncio.Task.cancel()`), which closes the HTTP response stream; that stream close is the cancellation signal under test. The legacy path uses the SDK's `notifications/cancelled` signal (see §4 and `state_model.md` §4.2), not a bare disconnect. A separate OS-level network cut was not simulated at Gate 0.
6. **Proxy POST-only.** See §6. No fault injection, no strict Header/Body validation, no business-rule enforcement.
7. **CI not run.** There is no remote; the workflow file is an unexecuted skeleton. Not claimed as ran.
8. **Prettier CI scope.** Prettier 3.10 would reformat the frozen pack documents (50 files). `.prettierignore` excludes pack-owned docs/artifacts and generated evidence so the exact `lint` script (`prettier --check .`) passes on product-owned files; `pnpm lint` was run locally and passed.
9. **No Gate 1+ code.** No UI, database, Oracle, payment simulator, fault scheduler, or authentication was built. No push occurred.
