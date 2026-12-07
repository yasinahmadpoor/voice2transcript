# Workspace Sections Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Make setup, optional customization, results, and history easier to navigate.
**Architecture:** Independent CSS grid columns, native details/summary controls,
and small additions to existing frontend controllers. Preserve form field IDs and
their submission behavior.
**Tech Stack:** Django templates, vanilla JavaScript, CSS, Node tests, Chromium.
**Spec:** `docs/superpowers/specs/2026-12-07-workspace-sections-design.md`

## Constraints and review focus
No new dependencies/API changes. Preserve values while disclosures collapse;
summaries must follow resets/account changes. Open collapsed invalid sections.
Explicit navigation alone may scroll; late responses must respect account and
recording changes. Independent history placement must survive long setup content,
320px reflow, long model names, and either theme.

### Task 1: Summaries and intentional navigation
**Files:** `tests/frontend.test.cjs`, `apps/transcriptions/static/transcriptions/app.js`, `apps/transcriptions/static/transcriptions/meeting-context.js`.
**Interfaces:** `MeetingContext.updateSummary()` updates `meeting-context-summary`;
`updateModelSummary()` updates `model-settings-summary`; existing prompt controls
update `instructions-summary`; `openRecording(jobId, job = null)` loads the chosen
recording independently; `revealTranscript(jobId, generation, navigation)` guards
explicit focus/scroll.
- [x] Write failing tests for context/model/prompt summaries, ready counts,
  hidden-section validation, explicit navigation versus polling, reduced motion,
  and disclosure value preservation.
- [x] Run `node --test tests/frontend.test.cjs` and confirm new behavior fails.
- [x] Implement updates at input/save/reset/selection points, avoiding polling focus changes.
- [x] Run frontend tests and confirm success.

### Task 2: Template and responsive layout
**Files:** `apps/transcriptions/templates/transcriptions/index.html`, `static/css/site.css`, `docs/guides/transcriptions.md`.
- [x] Move history into a results-column wrapper after the transcript.
- [x] Group optional fields into consistently styled native disclosures with summaries.
- [x] Compact the heading; keep upload/language/submit visible and show ready count.
- [x] Verify browser layout, disclosure preservation, validation focus, history
  placement, mobile order, both themes, and long-content cases.

### Task 3: Verification and preview
- [x] Run Node regressions, Django checks, and applicable template/API tests.
- [x] Review the whole change, resolving material findings with regressions.
- [x] Refresh the Docker preview using installed dependencies and verify served assets.
- [x] Record verification and deployment outcome.

## Verification outcome
- Full suites: 135 Django tests and 59 Node tests passed; JavaScript syntax and
  `git diff --check` passed.
- Fresh read-only review identified stale A→B→A navigation and batch View waiting
  on another recording's shared poll. Both were reproduced by failing regressions
  and fixed with explicit navigation tokens and direct recording metadata loads.
- Chromium synthetic-data checks at 1440/820/700/375/320px in both themes confirm
  history remains immediately below the transcript, desktop setup expansion does
  not move history, and mobile section order follows setup/result/history.
- Browser checks verify collapsed form values are preserved, native invalid fields
  reopen their section, long model summaries wrap, all result states render,
  explicit navigation focuses/scrolls to the result, and reduced motion is respected.
- Existing history focus/scroll, dialog, language picker, login, and theme checks
  pass. No measured normal-text contrast failures or horizontal page overflow in
  the sampled workspace views. Desktop, mobile, and expanded screenshots inspected.
- Docker preview refreshed at localhost:8000; health endpoint returns `{"ok":true}`.
- Audit artifacts stay outside the repository in `/tmp/opencode`.
