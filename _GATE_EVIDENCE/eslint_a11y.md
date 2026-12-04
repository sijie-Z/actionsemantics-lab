# ESLint + jsx-a11y lint gate

**Branch:** `feature/eslint-a11y`
**Issue:** #33 M12

## What changed

- Added a root ESLint 9 flat config with `@typescript-eslint/parser` and
  `eslint-plugin-jsx-a11y` for `apps/web/**/*.{ts,tsx}`.
- `pnpm lint` now runs `prettier --check .` **and** `eslint apps/web`.
- Fixed the three label-association warnings in the fault dry-run result
  (`Fingerprint`, `Fired fault IDs`, `Unmatched fault IDs`) by using headings
  for non-control text.
- Regenerated `web-licenses.json` / `SUPPLY_CHAIN.md`; the only review group is
  the pre-existing `caniuse-lite` CC-BY-4.0 entry. No DISALLOWED license.

## Verification

```text
pnpm lint
Checking formatting...
All matched files use Prettier code style!
(eslint apps/web: 0 problems)

pnpm --filter @asl/web exec tsc --noEmit
exit 0

pnpm --filter @asl/web test
exit 0

pnpm --filter @asl/web build
exit 0

uv run python scripts/supply_chain.py
SUPPLY=0
```

## Still open

M10 UNKNOWN browser fixture, M9 demo dataset/index depth, true connection-time
DNS pinning, and remaining M/L UI polish.
