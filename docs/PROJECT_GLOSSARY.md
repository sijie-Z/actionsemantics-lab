# Glossary

| Term | Definition |
|---|---|
| User Intent | User's business request (e.g. refund one case) |
| Logical Action | One business operation identity across possible attempts |
| Attempt | One attempt made by an Agent/Client to call a tool |
| JSON-RPC Request ID | MCP wire-level request identifier; may be string or number and is not a business identity |
| MCP Request Record ID | Internal UUID identifying a captured request row in ActionSemantics |
| Server Execution | One server-side handler execution |
| Business Effect | A durable effect in the backend ledger (refund, charge, inventory mutation) |
| Effect Oracle | Independent observer that reads the backend's authoritative test state |
| Idempotency Key | Stable business key used by the side-effecting service to deduplicate retries |
| Payload Fingerprint | Canonical hash of the fields that materially determine an effect |
| Late Commit | Business operation commits after the caller has already timed out/ended its wait |
| Post-Commit Response Loss | Backend committed, but caller did not receive the acknowledgement |
| Gateway Cancellation | Request stream closure / cancellation observed at gateway/transport layer |
| Read-model lag | Committed state is not yet visible to the queried read path |
| Unknown Outcome | Available evidence cannot determine whether the effect committed |
| Protocol Profile | Explicit MCP revision/transport behavior under test |
| Fault Schedule | Deterministic fault plan with seed and intended trigger points |
| Causal Correlation | Evidence-backed relation between intent, attempt, request, execution and effect |
| Three-Lane Timeline | Agent/Client, MCP/Server, Business Effect/Oracle visualization |
| Conformance | Observed behavior satisfies the selected protocol and business contract |
