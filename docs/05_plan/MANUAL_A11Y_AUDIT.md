# Manual accessibility audit checklist

**Status: OPEN — requires a human reviewer.** This document defines the manual
pass that automated checks cannot replace. The P2 accessibility item stays open
until this checklist is completed and signed.

## Scope and shipped theme

- The web UI currently ships **one dark theme** (`apps/web/app/globals.css`
  sets `color-scheme: dark`); there is no light theme or theme toggle. Audit the
  shipped theme and record that there is no light variant. If a light theme is
  added later, repeat the contrast section for it.
- Pages to audit:
  - Login (valid, invalid bootstrap token, error state)
  - Workspace / scenario creation
  - Run detail (PASS/UNKNOWN/ERROR states, verdict history, raw data, paged
    events)
  - Timeline
  - Reliability Matrix
  - Faults / fault support
  - Demo index and one demo dataset
  - Not-found route

## Automated baseline (already in CI)

`apps/web/tests/browser-check.mjs` runs axe-core with
`wcag2a`, `wcag2aa`, `wcag21a`, `wcag21aa` and `wcag22aa` tags on login (error
state), workspace, run detail, demo index, demo dataset, matrix and faults, and
fails on serious/critical violations. It also checks keyboard Tab order and
visible focus on the workspace, and that visible form controls are at least
16px at a 390px viewport.

Passing automation is not a signed accessibility audit.

## Manual steps

### 1. Keyboard

For each page, use only the keyboard:

- [ ] Tab and Shift+Tab reach every interactive control in a logical order.
- [ ] Enter activates links/buttons; Space activates checkboxes, buttons and
      selects; Escape closes dialogs/menus if present.
- [ ] Focus is always visible and does not land on hidden/disabled controls.
- [ ] Scrollable tables and raw-data blocks can be reached and scrolled.
- [ ] No keyboard trap; the skip link moves focus to the main content.

### 2. Screen reader

Use NVDA + Chrome (or VoiceOver + Safari); record the exact version.

- [ ] Page title, headings and landmarks are announced in a useful order.
- [ ] Form labels are announced; required fields and validation errors are
      associated and read when they appear.
- [ ] Buttons and links have meaningful names; icon-only controls; status
      messages are announced (live regions where appropriate).
- [ ] Tables announce row/column headers; scrollable regions are labelled.
- [ ] Timeline and verdict history remain understandable without color alone.

### 3. Forms and feedback

- [ ] Login errors are announced and focus moves to the error summary.
- [ ] Scenario creation errors are announced and identify the field.
- [ ] Run cancel/replay/revoke actions expose their result (success or error)
      to assistive technology.
- [ ] Disabled controls (for example the fixed UNKNOWN-on-deadline checkbox)
      are announced as disabled with the explanatory note.

### 4. Contrast and visual

- [ ] Text and meaningful icons meet WCAG 2 AA contrast in the dark theme.
- [ ] Focus indicators meet non-text contrast (3:1) against adjacent colors.
- [ ] Status colors are not the only signal; labels/text accompany them.
- [ ] Content remains usable at 200% zoom and at a 390px viewport.

### 5. Motion and timing

- [ ] No essential content depends on animation; transitions can be reduced
      (`prefers-reduced-motion`) without losing information.
- [ ] Polling/streaming updates do not steal focus or flood announcements.

## Record

Copy this block into the audit record and fill it in:

```text
browser:
os:
screen_reader:
screen_reader_version:
tested_pages:
keyboard_results:
screen_reader_results:
theme_contrast_results:
zoom_and_mobile_results:
known_issues:
reviewer:
date:
```

## Exit criteria

- All checklist items are checked or have a recorded, accepted known issue.
- Known issues have an owner and a follow-up link.
- The completed record is committed under `_GATE_EVIDENCE/` and referenced from
  `docs/IMPLEMENTATION_STATUS.md`; only then may the P2 accessibility item be
  marked CLOSED.
