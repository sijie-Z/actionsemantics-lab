# Proxy helper unit tests

**Date:** 2026-12-10
**Branch:** `feat/proxy-helper-tests` (base `develop`)
**Scope:** cover the proxy's pure helpers, which carried the largest partial-
branch block in the branch-coverage report (20 partials in
`services/proxy/app.py`). Gates 0–7 remain `PASS`/`SUPERVISOR_REVIEWED`.

## What changed

- `tests/unit/test_proxy_helpers.py` (new, 11 tests):
  - header forwarding strips hop-by-hop/framing/internal headers on requests
    and hop-by-hop/framing on responses, preserving MCP headers;
  - `_decode_name` handles plain and `=?base64?…?=` values and raises on
    invalid Base64;
  - `_find_param` prefers `params.arguments` over decoy top-level parameters,
    normalises case/dashes, and handles non-dict params/arguments;
  - `_header_value_matches` covers booleans, integers, strings and lists;
  - `_validate_mcp_params` accepts matches, skips unknown parameters, rejects
    mismatches and invalid Base64;
  - `_validate_modern` covers legacy passthrough, required-version rejection,
    accept/method/name/meta mismatches and named-method requirements;
  - `_fault_attempt_targets`/`_fault_matches` cover attempt filters, booleans,
    strings and method filters.

## Verification

| Check | Result |
|---|---|
| `uv run pytest tests/unit/test_proxy_helpers.py -q` | 11 passed in 0.57 s |
| ruff / format / mypy | exit 0 |

CI runs the same tests in the unit lane and the full suite in integration.

## Limits

- These are helper-level tests; request handling, streaming and fault
  injection remain covered by the protocol/integration tests.
- The tests document current behaviour (for example, the proxy intentionally
  skips `Mcp-Param-*` headers with no matching body parameter).
