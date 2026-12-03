# Idempotency / exactly-once research — 2026-12-03

Access date: 2026-12-03. This note collects authoritative sources and the invariants that a black-box workbench can actually test. It is not a claim that ActionSemantics Lab can prove exactly-once.

## Verified sources

### Payment/idempotency APIs

- **Stripe — Idempotent requests** (https://docs.stripe.com/api/idempotent_requests), accessed 2026-12-03: v1 saves status + body once execution begins and replays it, including 500s; keys ≤255 chars, UUIDv4 advised; scoped to one operation in an account for ≥24h; reuse after pruning executes anew; parameter mismatch errors; GET/DELETE ignore keys. A 409 means the same key is still in flight: wait, then retry same key/params; a new key can start a second operation. 5xx is indeterminate; `Idempotent-Replayed` and `Stripe-Should-Retry` headers help. v2 uses a 30-day window and resumes failed/partial work rather than replaying.
- **AWS Builders' Library — Making retries safe with idempotent APIs** (https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-APIs/), accessed 2026-12-03: caller-supplied `ClientToken` scoped to caller+token; mismatch is a validation error; dedup record and mutation must be one ACID unit; retention is resource lifetime plus an interval; responses need only be semantically equivalent. SQS FIFO documents a 5-minute dedup interval (https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/FIFO-queues-exactly-once-processing.html).
- **Google AIP-155** (https://google.aip.dev/155), accessed 2026-12-03: optional `request_id`; duplicate returns the prior successful response; "any reasonable timeframe"; no mismatch/concurrency rule specified.
- **Google Pub/Sub exactly-once** (https://docs.cloud.google.com/pubsub/docs/exactly-once-delivery), accessed 2026-12-03: pull-only, same-region, per-message-ID; nack/deadline redelivery and publisher duplicates remain, so consumer idempotency is still required.
- **Azure Idempotent Consumer** (https://learn.microsoft.com/en-us/azure/architecture/patterns/idempotent-consumer), accessed via search index 2026-12-03: at-least-once + deduplicating consumer yields "effectively-once"; dedup marker atomic with effect; TTL exceeds redelivery window.
- **Adyen idempotency** (https://docs.adyen.com/development-resources/api-idempotency/), accessed 2026-12-03: `idempotency-key` ≤64 chars, company-account scope, 7–14 days, in-flight duplicate 422/409 code 704, regions not cross-checked.
- **PayPal idempotency** (https://developer.paypal.com/api/rest/reference/idempotency/), accessed 2026-12-03: `PayPal-Request-Id` unique per request/API type, 38 chars, returns current status not a replay, omitting the header duplicates, simultaneous requests may fail the second.
- **IETF draft-ietf-httpapi-idempotency-key-header-09** (https://datatracker.ietf.org/doc/draft-ietf-httpapi-idempotency-key-header/), 2026-11-21: key must not be reused with a different payload; optional fingerprint; mismatch fails (422 SHOULD), in-flight duplicate 409, missing key 400; retention server-defined. Active I-D, not an RFC.

### MCP idempotency reality

- **MCP Tools spec 2025-06-18** (https://modelcontextprotocol.io/specification/2025-06-18/server/tools), accessed 2026-12-03: `tools/call` carries only name + arguments; tool annotations MUST be treated as untrusted.
- **MCP blog, 2026-03-16** (https://blog.modelcontextprotocol.io/posts/2026-03-16-tool-annotations/), accessed 2026-12-03: `readOnlyHint`/`destructiveHint`/`idempotentHint`/`openWorldHint` are hints with pessimistic defaults; "Every property is a hint"; `idempotentHint` only means "Safe to retry on failure." **No protocol-level idempotency key exists.**

### Exactly-once research / consistency testing

- **LIMBO** — arXiv:2609.29095, Jiapeng Li, 24 Sep 2026 (https://arxiv.org/abs/2609.29095), accessed 2026-12-03: 25,930 episodes, 12 boundary faults, hidden effect ledger; no verification-only policy guarantees exactly-once under late commits without an in-flight bound; universal keys cut duplicates 28%→4%; 90% false success. 2026 preprint.
- **IdempotencyBench** — repo https://github.com/gssanjana4/idempotencybench, "Exactly Once Across Retries and Restarts…" (Swamy, 2026, DOI 10.5281/zenodo.24165778), accessed via search index 2026-12-03: IVR over 320 tasks, 5 retry modes, MCP evaluation interface. 2026 artifact.
- **RetryBench** — arXiv:2610.15884, Oct–Nov 2026, accessed 2026-12-03: retry permission vs recovery, 1,728 decisions; key wording/order changes reuse. Preprint.
- **Jepsen analyses** — https://jepsen.io/analyses, accessed 2026-12-03: opaque-box fault injection, histories vs model; "cannot prove correctness, only find errors."
- **Elle** — arXiv:2003.10554, Kingsbury & Alvaro, 2020 (https://arxiv.org/abs/2003.10554), accessed 2026-12-03: dependency-graph inference of isolation anomalies from client-observed histories.

### MCP tooling

- Official conformance suite (https://github.com/modelcontextprotocol/conformance): protocol/schema only; no side-effect/idempotency checks in published scenarios.
- `mcp-rig` 0.4.1 (https://github.com/gorkemgul/mcp-rig): injects `drop_response`/disconnect, retries, verifies effect counts, lints `retry-unsafe`; README reportedly found 4/11 OSS servers double-applying. Verified via search index only.
- `mcp-test-harness` (https://github.com/vaquarkhan/mcp-test-harness): `assert_tool_idempotent(..., runs=3)` and `assert_idempotency_key`. Verified via search index only.
- **Helland** — "Idempotence Is Not a Medical Condition," ACM Queue 10(4), Apr 2012, DOI 10.1145/2181796.2187821: retries are normal; idempotence makes them safe. Full text 403; metadata via ACM/DBLP.

## Key invariants for black-box testing

- Same key + same payload k times → exactly one committed effect; assert ledger/effect counts, not byte-identical responses.
- Same key + different payload → deterministic 4xx and zero new effect, never a silent second execution.
- Different keys + same payload → k effects; the key, not the payload, is identity.
- Concurrent same key → at most one effect; loser gets 409/422 or fails.
- Timeout/5xx → UNKNOWN, not failure; same-key retry must not double, new-key retry may.
- Money: ledger sum equals expected; no duplicate capture; refunds ≤ captures.
- Status monotonic/terminal; read-after-write converges; read-model lag appears as delay, not absence.
- Durability/scope: key survives restart within retention; scope differs by endpoint/region/account.
- `idempotentHint:true` must match observed repeats.

## What cannot be proven black-box

- Atomicity of dedup-store write + business effect (needs crash-point injection).
- That a 500/timeout had no effect (indeterminate by definition).
- Exactly-once under unbounded late commits/partitions (LIMBO impossibility).
- Behavior after key expiry/pruning (Stripe explicitly executes anew).
- Absence of races (Jepsen: tests raise probability only).
- Effects not exposed by read APIs (email/webhook), internal replication/ledger state.
- Whether a missing read is lag or lost write; whether dedup used the key or request content.

## Implications for ActionSemantics Lab

- Make `idempotency_key` an explicit tool argument; MCP has no protocol key and JSON-RPC IDs change per attempt.
- Grade against a hidden effect ledger plus reconciliation/read endpoints, not response strings.
- Fault matrix: lost ACK, 500-after-commit, late commit, duplicate delivery, disconnect, restart, read lag, concurrent same-key.
- Test payload mismatch, scope boundaries, and post-retention reuse via simulated clock.
- Model UNKNOWN explicitly; require lookup-by-key reconciliation; score false success separately.
- Vary contract (optional vs required key) and wording; the contract dominates under in-flight faults.
- Report "no duplicate observed under fault set F", never "proven exactly-once."
