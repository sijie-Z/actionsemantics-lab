# Milestone Acceptance Gates

## Gate 0 — Protocol and SDK feasibility

- [ ] Exact SDK version pinned.
- [ ] Modern 2026-07-28 tool call passes.
- [ ] Legacy 2025-11-25 client path passes or SDK limitation is documented with reproduction.
- [ ] SSE response stream can be forwarded incrementally.
- [ ] Client disconnect and server cancellation are separate events.
- [ ] Header/Body consistency tests pass.

**Fail action:** do not build UI. Resolve SDK/proxy feasibility or narrow proxy scope.

## Gate 1 — Independent truth

- [ ] Reference refund service writes to business ledger.
- [ ] Oracle reads ledger through read-only role.
- [ ] Agent/Proxy cannot access Oracle credentials.
- [ ] Oracle sees 1 effect after a normal refund.
- [ ] Oracle can identify 2 effects after deterministic duplicate injection.
- [ ] Oracle returns UNKNOWN when read model is stale and no authoritative state is available.

## Gate 2 — Fault reproducibility

- [ ] Before-forward drop results in zero effects.
- [ ] Post-commit response loss shows effect committed and caller response absent.
- [ ] Detached late commit completes after client-facing timeout.
- [ ] Cancellation before commit is observed by the fixture server and stops the test operation.
- [ ] Same fault seed reproduces the same scheduler plan 10/10 times.
- [ ] Actual wall-clock timing may vary; report scheduled vs actual time.

## Gate 3 — Contract correctness

- [ ] same Key + same canonical effect payload does not create a second effect.
- [ ] same Key + changed effect payload is rejected.
- [ ] different Key is a distinct logical operation only when the contract says it is.
- [ ] ignored diagnostic fields do not change fingerprint.
- [ ] fields that change the real business effect do change fingerprint.
- [ ] amount uses integer minor units / Decimal.

## Gate 4 — Causal evidence

- [ ] Run, Logical Action, Attempt, MCP Request, Server Execution and Effect IDs persisted.
- [ ] request ID changes across retries without losing logical action grouping.
- [ ] each causal edge has a `link_method` (EXPLICIT/CONTRACT/HEURISTIC/UNKNOWN) and separate evidence `confidence` (HIGH/MEDIUM/LOW/UNKNOWN).
- [ ] SDK v2.3.0 HeaderMismatch tool re-list/retry is tagged CLIENT_SDK; first rejected call has zero effect.
- [ ] trace_id is optional observation metadata only.
- [ ] Oracle evidence is separate from Agent response.

## Gate 5 — Product end-to-end

- [ ] User can create project/target/contract/scenario.
- [ ] User can start a scripted run.
- [ ] UI shows run lifecycle and live/near-live events.
- [ ] Three-lane timeline shows Agent, MCP and Backend events.
- [ ] Reliability report shows contract verdict and actual effect count.
- [ ] Replay runs only in a fresh registered sandbox.
- [ ] HTML/JSON/JUnit artifacts export successfully.

## Gate 6 — Security and packaging

- [ ] Default target allowlist blocks arbitrary production/public endpoints.
- [ ] SSRF tests block cloud metadata/link-local/loopback escapes except explicit local fixture route.
- [ ] Oracle read-only grants verified by negative write test.
- [ ] Oracle cannot read MCP Server or provider idempotency tables; it reads only authoritative provider effects and approved read projection.
- [ ] Sensitive credentials absent from logs and reports.
- [ ] no Docker socket in Agent/target container.
- [ ] Docker Compose starts from clean checkout.
- [ ] static demo cannot trigger live runs.
- [ ] FastAPI returns 401 without/with invalid `ASL_CONTROL_API_TOKEN` on every non-health endpoint.
- [ ] `/health` returns no secrets or sensitive configuration.
- [ ] Browser BFF mutations reject missing/wrong Origin, cross-site Fetch Metadata and missing/invalid `X-ASL-CSRF`.
- [ ] FastAPI bearer token never appears in browser JS, HTML, localStorage, logs or exported artifacts.
- [ ] Runtime DB-role negative tests prove `asl_control_login` cannot UPDATE/DELETE `control.run_events`, `control.oracle_snapshots`, `control.effect_contracts`, `control.scenarios`, and `asl_payment_login` cannot UPDATE/DELETE `provider.refund_effects`.

## Gate 7 — Competitive differentiation

- [ ] Compare current versions of Agent Effects Testkit, CATT, MCP Failure Lab and AgentCheck.
- [ ] For each exact workflow, record tested commit/release and command output.
- [ ] Identify at least one material protocol lifecycle + business effect workflow not directly covered at equal fidelity by the nearest projects.
- [ ] If none, stop claiming standalone novelty; reposition as an interoperability extension or upstream contribution.
