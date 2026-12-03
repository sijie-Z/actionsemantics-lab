# Static read-only Replay demo evidence — FR-068 / ASL-0902

**Branch:** `feature/static-demo`
**Commit:** `f73fc84 feat(demo): add static read-only replay page`
**Date:** 2026-12-04

## What was added

- `/demo` server-rendered page using bundled JSON only:
  - no `"use client"` hooks, `fetch`, `apiJson`, API key, Control API call, or
    target execution;
  - prominent banner: pre-recorded, synthetic, no target executed;
  - run metadata, Oracle verdict table, contract violations, fault schedule,
    three-lane Agent/MCP/Backend timeline and raw events.
- Self-contained data under `apps/web/app/demo/data/`:
  - `report.json` copied from the synthetic fixture;
  - `events.json` converted from the synthetic JSONL fixture (14 events, same
    values/order);
  - `SOURCE.md` documents provenance and the synthetic/no-live-endpoint rule.
- `Demo` nav link added; no BFF allowlist change because the page makes no API
  request.

## Verification

```text
pnpm --filter @asl/web exec tsc --noEmit
exit 0

pnpm --filter @asl/web test
17 passed (5 new demo-data tests)

pnpm lint
All matched files use Prettier code style!

pnpm --filter @asl/web build
Compiled successfully; /demo is a static (prerendered) route
```

The demo-data tests assert the FAIL/2-effect result, 14 events with shared
`run_id` and increasing sequence numbers, lane mapping, absence of
secret-like keys/values and absence of live HTTP endpoints.

A runtime smoke check against `next start` returned the rendered `/demo` HTML
with `Pre-recorded`, `FAIL`, `COMMITTED`, `FC-001` and
`provider.effect.committed`. No browser screenshot was taken.

GitHub Actions PR #23: 9/9 required checks green, including `real-stack` and
`Analyze (javascript-typescript)`.

## Limitations

- The page is a frozen illustrative fixture; it is not a live target runner and
  must not be replaced with live run output.
- No Playwright/browser screenshot in this iteration; build + HTTP smoke only.
- The three-lane grouping is a static source-component mapping, not the live
  timeline API.
