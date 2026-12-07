# Frontend UX Audit and Fix Plan

**Goal:** Repair confirmed frontend usability/accessibility defects using UI/UX Pro Max guidance and browser measurements.
**Stack:** Django templates, vanilla JavaScript and CSS; preserve existing visual identity and dependencies.

## Confirmed issues
- Light-theme muted text falls below 4.5:1 contrast (approximately 3.97:1 on page background).
- Many help labels use 8–11px text; common actions and disclosures are only 14–37px tall.
- History grid tracks overflow inside a clipped panel at 320–375px; status information is offscreen.
- Default grid stretching makes the transcript/editor as tall as all expanded input settings.
- History polling replaces focused buttons without restoring keyboard focus.
- Structured API validation errors are replaced by a generic error; invalid saved instructions do not focus/identify the field.
- Long-running panel `aria-busy` blocks live status announcements; processing timers can produce repeated announcements.
- Completed progress text incorrectly recommends resume, and the static Gemini footer is inaccurate for other providers.

## Execution
- [x] Write and run failing behavioral regressions for history focus, API error text, prompt field focus, and truthful progress/live status.
- [x] Fix those behaviors in `app.js`; adjust accessible descriptions and live regions in the workspace template.
- [x] Fix semantic color tokens, readable typography, control sizes, focus clipping, narrow history layout, long text, toasts/dialogs, and editor sizing in existing CSS.
- [x] Run existing frontend tests, Django checks, and focused API/template regression tests.
- [x] Refresh the container preview with installed dependencies. Inspect Chromium login/workspace, populated history, transcript, dialogs, and language picker at desktop/tablet/mobile sizes in both themes, including reduced motion and reflow at 320px. Mobile fields use 16px text to avoid focus zoom.

## Verification rules
Browser audit uses synthetic API data, without accessing user recordings or changing account preferences. Measure text contrast after theme transitions finish. Distinguish page overflow from clipped internal grid tracks. Verify control dimensions, focus visibility, and field font sizes at mobile widths. Commit only when requested.

## Results
- Full suites: 135 Django tests and 51 Node tests passed; system checks and JavaScript syntax passed.
- Five behavioral regressions were observed failing and then passing, including structured API errors and prompt validation recovery.
- Fresh read-only review found history-scroll reset and repeated unchanged progress announcements; both fixed and covered by regressions.
- Chromium audit at 1440/820/700/375/320px in light/dark themes found no normal-text contrast failures in sampled visible workspace text and no horizontal overflow. Common buttons/disclosures are at least 44px tall. Mobile history no longer has hidden overflowing grid tracks.
- Real-browser checks confirm focus remains visible in a 30-recording history after refresh (scrollTop 1437 before/after), language keyboard selection, modal focus/Escape, invalid-prompt focus/default recovery, and reduced motion.
- Login checked at 320/375/820/1440px in both themes. Screenshot review additionally caught a missing word separator when the mobile heading hides a line break; spacing corrected.
- Synthetic browser audit artifacts and helper scripts are kept outside the repository in `/tmp/opencode`.
