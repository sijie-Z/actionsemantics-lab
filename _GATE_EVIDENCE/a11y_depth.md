# A11y depth: navigation semantics and table regions

**Date:** 2026-12-09
**Branch:** `feat/a11y-depth` (base `develop` `7274e97`)
**Scope:** the remaining a11y depth from the gap register. Gates 0–7 remain
`PASS`/`SUPERVISOR_REVIEWED`; this is post-gate hardening.

## What changed

- `apps/web/components/nav-links.tsx` (new): primary navigation marks exactly
  one link with `aria-current="page"`; section links also cover their detail
  routes (`/runs/[id]` highlights Runs, `/demo/[id]` highlights Demo). The
  layout nav is now `<nav aria-label="Primary">`.
- Table headers: every `<th>` inside a `<thead>` gained `scope="col"` across
  the web app (6 files); row headers in bodies are untouched.
- Table regions: tables on the workspace, run list, run detail and matrix pages
  are wrapped in `.table-scroll` (`overflow-x: auto`) so wide tables scroll
  instead of forcing the page sideways on narrow viewports.
- `scripts/validate_specs.py`: the manifest walker now excludes `.git` (and the
  other ignored names) when they appear as a *file*, which is what a linked
  worktree has. Manifests generated in a worktree now match a normal checkout;
  without this, CI rejected the extra `.git` entry.
- Browser check: asserts the labelled nav, the single `aria-current` link on
  the workspace and on a run detail, and the presence of a table scroll region.

## Verification

| Check | Result |
|---|---|
| `pnpm lint` | exit 0 |
| `pnpm --filter @asl/web test` | 27 passed |
| `pnpm --filter @asl/web build` | exit 0 |
| `pnpm --filter @asl/web browser-check` | exit 0; nav/aria-current/table-region assertions pass |
| `validate_specs.py --check-manifest` (worktree) | PASS, no `.git` entry |
| `uv run pytest -q` | pending: UI-branch suite occupies the host DB; CI runs the full suite |

## Limits

- Colour contrast was not re-measured; the existing theme classes are unchanged.
- `scope="col"` is applied mechanically to thead cells only; complex tables
  with merged cells would need per-table review.
- The scroll region is a div with overflow, not a focusable region; keyboard
  users scroll it with the page.
- No automated axe/pa11y run was added; assertions target the specific
  semantics changed here.
