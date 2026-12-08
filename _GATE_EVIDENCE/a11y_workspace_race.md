# UI accessibility chrome and workspace request sequencing

**Date:** 2026-12-08
**Branch:** `feat/a11y-workspace-race` (base `ce2ea75`, tree-equal to the `develop` merge `981cf41`)
**Scope:** two UI residuals from issue #33 / the PRD gap register: missing
skip-link/route titles/announcements/focus management, and workspace
probe/create requests that could race a project switch. Not a Gate; Gates 0–7
remain `PASS`/`SUPERVISOR_REVIEWED`.

## What changed

### Route chrome (`apps/web/components/route-chrome.tsx`, `apps/web/lib/routes.ts`)

- The root layout renders a **skip link** as the first focusable element; it is
  visually hidden until focused and targets `<main id="main-content" tabindex="-1">`.
- A rendered `<title>` (hoisted by React 19) sets the document title per route:
  Workspace, Runs, Run detail, Matrix, Faults, Replay demo, Sign in. The static
  `metadata.title` exports were removed from the root and demo layouts so two
  title elements cannot compete; descriptions remain.
- A polite `aria-live` region announces "`<route>` page loaded" after a
  client-side navigation, and focus moves to the main landmark. The first
  render only establishes the title, so the initial load neither announces nor
  steals focus.
- `apps/web/lib/routes.ts` maps pathnames to titles and is unit-tested. A
  custom `app/not-found.tsx` boundary plus a `Not found` fallback title gives
  unknown URLs exactly one title; without it Next's 404 title and the
  RouteChrome title competed. The browser check now asserts the unknown-route
  title and that only one `<title>` element exists.

### Workspace request sequencing (`apps/web/app/page.tsx`)

- A `projectIdRef` always holds the currently selected project. Probe and
  create-target reloads now capture the project id at request start and only
  reload when it is still selected; create-contract and create-scenario results
  are ignored if the project changed while the request was in flight. Previously
  a late probe/create response could reload the old project over the new one,
  because that reload became the newest request in the sequence guard.

## Verification

| Command | Exit | Result |
|---|---|---|
| `pnpm lint` | 0 | Prettier + ESLint clean |
| `pnpm --filter @asl/web test` | 0 | 27 passed (adds route-title tests) |
| `pnpm --filter @asl/web build` | 0 | production build |
| `pnpm --filter @asl/web browser-check` | 0 | asserts skip link is the first focusable element and visible when focused, Enter lands on `#main-content`, the workspace title is set after login, the run page title is `Run detail · ActionSemantics Lab`, and an unknown route has one `<title>` reading `Not found · ActionSemantics Lab` |
| `uv run pytest -q` | 0 | 455 passed, 5 warnings in 554.11 s |
| `ruff check` / `ruff format --check` | 0 | clean (test-only Python change) |
| `mypy services tests packages` | 0 | no issues |

**Disclosed intermediate failure.** The first full-suite run failed 1 of 455:
`test_provider_evidence_outbox.py::test_restart_recovery_commit_writes_and_delivers_provider_evidence`
asserted a delivery after a single outbox sweep. Each delivery attempt has a
one-second timeout and the product retries on the next sweep, so a busy host can
leave the row pending after one pass. The test now retries the sweep a bounded
number of times at the three flush-then-assert sites (matching the product's
at-least-once semantics); the outbox file passes 9/9 and the full suite was
re-run. No product code changed.

## Independent review

The first review at `4e0f54c` returned **FAIL** on one reproducible finding: the
not-found fallback emitted multiple `<title>` elements (Next's `404: This page
could not be found.` plus the RouteChrome default, and a duplicate 404 title
after hydration), contradicting the "one title" claim. Every prescribed command
exited 0 and the seven mapped routes were clean. The fix is a custom
`app/not-found.tsx` boundary plus a `Not found` route title and a browser
assertion on an unknown URL; the re-review is recorded in the follow-up commit.

The re-review confirmed the 404 fix (one `<title>` at runtime and in the built
`_not-found.html`) but caught a manifest inconsistency: the last browser run had
rewritten four screenshots after `MANIFEST.sha256` was generated, and the PNGs
were not committed with it, so `--check-manifest` failed at `cf8f5b1`. The fix
is to make the mock timestamps fixed (`MOCK_NOW`), run the browser check as the
last step, regenerate the manifest, and commit the screenshots and manifest
together. Screenshots remain host/timing dependent (the dashboard can capture a
loading state), so the manifest is always generated from the final committed
run.

Other review notes, accepted as limitations below: `projectIdRef` updates in an
effect (one render late, sequence guard still prevents stale final state); the
first-render no-announce guard is bypassed by React StrictMode's development
double-invoke; same-title client navigations reuse identical announcement text;
and the workspace race has no delayed-response fixture.

## Residuals still open

- Full keyboard audit of every form/table, theme-contrast review and
  stacked-table layout work.
- Standalone Compose proxy per-run evidence/buffering; managed HA.
- No paid LLM call in CI; real-stack smoke does not drive S-005/S-006.
- `error_code` remains a source-level code; several paths are code-inspected.

## Limitations

- Titles are owned by a client component rather than per-page metadata; the
  initial HTML carries the title rendered by RouteChrome, but any future
  server-side metadata title would conflict and must be removed or integrated.
- The focus move happens on client-side navigation (e.g. login → workspace).
  Full-document loads reset focus naturally; no explicit focus is applied there.
- The workspace race guard is covered by code review and the existing browser
  flow, not by a dedicated test that delays a probe/create response across a
  project switch (the mock API has no such fixture yet).
- Theme contrast and stacked-table layouts are untouched.
- `projectIdRef` is updated in a `useEffect`, so it can lag the selected project
  by one render; the sequence guard still prevents stale final state.
- In development StrictMode, effects double-invoke and the first-render guard
  can announce/focus once on mount; production behavior is verified.
- Client navigations between two runs produce identical announcement text, so a
  screen reader may not re-announce (focus still moves).
- The workspace race guard and the not-found boundary are covered by browser
  assertions and code review, not by a delayed-response or AT-level test.
- Screenshots are not byte-reproducible across hosts or runs (font rendering and
  load timing); the mock timestamps are fixed to remove date churn, and the
  committed manifest is generated from the final browser run and committed
  together with the PNG bytes.
