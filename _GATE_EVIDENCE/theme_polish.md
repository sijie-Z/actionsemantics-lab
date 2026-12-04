# Theme/focus/reduced-motion polish

**Branch:** `feature/theme-polish`
**Issue:** #33 L-series

## What changed

- The dark UI now declares `color-scheme: dark` so native controls and
  scrollbars follow the theme.
- All interactive controls have a consistent `:focus-visible` accent outline
  with offset.
- `prefers-reduced-motion: reduce` collapses animations/transitions and scroll
  behavior.

## Verification

```text
pnpm lint
exit 0

pnpm --filter @asl/web build
exit 0
```
