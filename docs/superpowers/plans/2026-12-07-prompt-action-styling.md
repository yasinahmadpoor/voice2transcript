# Prompt Action Styling Implementation Plan

**Goal:** Make Save instructions, Preview final prompt, and Restore default easier to find and distinguish.
**Approved design:** Purple primary Save, outlined Preview, separated lower-emphasis Restore; larger targets, visible focus, readable disabled states, mobile stacking, feedback below the group.
**Architecture:** Scoped CSS and semantic template grouping; preserve existing button IDs and text updates so behavior stays consistent.
**Tech Stack:** Django templates, CSS, existing vanilla JavaScript.

## Tasks
- [x] Group the three native buttons directly below the instructions field, followed by shared help/status/errors. Use decorative CSS icons that survive JavaScript text updates.
- [x] Add theme-token styling, 44px minimum targets, enabled-only hover states, readable disabled states, and narrow-layout stacking.
- [x] Run existing Node tests and Django checks. Inspect desktop/mobile rendering in Chromium when available; add no implementation-mirroring styling tests.
- [x] Build an updated preview layer from installed container dependencies, collect static files, restart the preview, and verify HTTP-served markup and CSS.

## Review focus
Button labels remain available to assistive technology; icons convey no extra information. Keyboard focus inherits the existing visible outline. Light/dark styles reuse semantic tokens. CSS remains confined to prompt actions. Mobile controls must not overflow. Existing save/restore/preview behavior and text updates remain intact.

## Verification
46 Node tests pass; Django system checks and `git diff --check` pass. Chromium
rendering checked at 1440px, 820px, and 375px in both themes: all controls meet
the 44px target, no horizontal overflow, and mobile buttons stack. Desktop dark
and mobile light screenshots inspected. Preview refreshed on localhost:8000;
health endpoint and HTTP-served template/CSS verified.
