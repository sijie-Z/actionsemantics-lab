# ADR-003: Single Worker and PostgreSQL-Backed Run State for MVP

- Status: Accepted for MVP
- Date: 2026-12-03

## Decision

Use FastAPI + one local worker process and PostgreSQL for Runs, Events, Scenario versions and Artifacts metadata. Do not add Redis, Kafka or Kubernetes in MVP.

## Rationale

- One-person project; simple topology improves debuggability.
- Run volume is local/low concurrency.
- PostgreSQL already stores business/reference evidence and control-plane state.
- A single-worker constraint removes premature distributed-lock complexity.

## Constraints

- Worker must have bounded execution, graceful shutdown and explicit orphan detection.
- If multi-worker is introduced later, use leases/fencing tokens and `SELECT ... FOR UPDATE SKIP LOCKED`; document concurrency semantics.
- Do not assume a DB event record and an external side effect are in one atomic transaction.
