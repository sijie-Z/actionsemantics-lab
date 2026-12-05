# ADR-005: LLM Replay Restores Behavior From the Snapshot and Pins the Endpoint

- Status: Accepted
- Date: 2026-12-06

## Decision

A paid LLM replay separates credentials from behavior:

- The server environment supplies only `ANTHROPIC_API_KEY` and the endpoint
  (`ASL_LLM_BASE_URL`, defaulting to `https://api.anthropic.com`).
- The source run snapshot supplies the behavior-affecting configuration:
  model, `max_tokens`, timeout, input/output pricing and the effective cost
  budget. These values are restored even when today's `ASL_LLM_MODEL` or
  pricing environment differs.
- Provider, prompt version and tool-schema SHA-256 are code identity. A
  mismatch fails closed with 409 rather than replaying a different experiment.
- The recorded base URL must equal the endpoint configured for the replay,
  after the same URL validation used for the environment. A replay never sends
  the server API key to an endpoint that is not currently configured, because
  normal (non-replay) source snapshots are not sealed.
- A missing API key returns 422 `LLM agent adapter is not configured`; other
  restore failures return 409.

The replay snapshot and manifest record the resolved LLM configuration
(including model, endpoint and pricing) but never the API key.

## Rationale

NFR-005 reproducibility requires the replay to reproduce the recorded
configuration, not today's environment. Strict environment equality made older
runs unreplayable after a model rename or a vendor price change, which is the
common case the snapshot exists to solve.

Sending the API key to a base URL read from an unsealed source snapshot would
turn database tampering into credential exfiltration. Pinning the endpoint keeps
the key scoped to an operator-configured destination while still restoring all
behavior-affecting values.

## Consequences

- Replaying against a retired gateway requires the operator to set
  `ASL_LLM_BASE_URL` to the recorded endpoint; the snapshot cannot redirect the
  key by itself.
- Legacy LLM snapshots without `base_url` or `parameters` still fail closed
  with 409; there is no inferred configuration.
- The real LLM lane remains a P1 observational lane and is not an acceptance
  gate. Tests use an injected runner and never make a paid provider call.
- Sealing normal run source snapshots would allow a future revision to consider
  trusting a recorded endpoint, but that is outside this decision.
