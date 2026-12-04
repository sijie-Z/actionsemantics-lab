# Demo data provenance

This directory is a self-contained, build-time copy of the repository's synthetic
fixtures:

- `docs/04_api/examples/run-report.json`
- `docs/04_api/examples/run-events.jsonl`

`report.json` is copied unchanged. `events.json` is the JSONL file converted to a JSON
array without changing values or order. No runtime fetch, import, or API call outside
`apps/web` is used.

## Synthetic and illustrative

The data is synthetic and illustrative only. It is a pre-recorded run, not a live
experiment. No real payment provider, target MCP server, Control API, or network
endpoint was executed to produce it, and the demo requires no API key.

- Run ID `11111111-1111-4111-8111-111111111111` is a fixed synthetic identifier.
- The trace ID and other identifiers in the events are fixed synthetic values.
- The scenario is a FAIL with two committed effects and two contract violations.
- Timestamps represent a deterministic fixture schedule, not measured model latency.

No credentials, bearer tokens, cookies, passwords, API keys, or live endpoint URLs are
present. Because this is frozen demo input, do not replace it with live run output.

## Additional static datasets

`pass-report.json`/`pass-events.json` and
`unknown-report.json`/`unknown-events.json` are synthetic demonstration fixtures
derived from the same frozen shapes. They are **not** measured runs: the PASS
fixture illustrates one effect and no violations, while the UNKNOWN fixture
illustrates nonterminal Oracle evidence that must never be promoted to PASS or
FAIL. They contain no live endpoints, credentials, or runtime API calls.
