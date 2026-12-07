# Personal Transcription Instructions Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Persist personal transcription instructions with explicit save and restore-default controls.
**Architecture:** One-to-one preference in the transcriptions app, authenticated GET/PUT/DELETE API, shared prompt fallback, and existing vanilla JavaScript workspace integration.
**Tech Stack:** Django 5.2, Python, vanilla JavaScript, Django tests, Node test runner.
**Spec:** `docs/superpowers/specs/2026-12-07-user-transcription-instructions-design.md`

## Global Constraints
- Preserve existing default metadata and immutable job snapshots.
- Resolve explicit nonempty prompt, personal prompt, application default.
- Preserve prompt text exactly; saved prompts must contain non-whitespace text and at most 20,000 characters.
- Reuse authenticated session/origin protection and existing styling. No dependencies or commits requested.

## Review Focus
- Account switching during pending saves must discard stale UI responses.
- Failed saves/restores must retain current text and saved preference state.
- Blank and non-string preference payloads must not mutate persisted settings.
- Omitted/empty request prompts must resolve equally in preview and submission.
- Settings reset and restore-default have distinct, documented behavior.

### Task 1: Database preference, API, and resolution
**Files:** `apps/transcriptions/models.py`, new migration `0011_user_transcription_preferences.py`, new `preferences.py`, `forms.py`, `views.py`, `urls.py`, `common/middleware.py`, `schema.py`, `tests/test_prompt_preferences.py`.
**Interfaces:** `effective_user_prompt(user) -> str`; `/transcription/preferences` returns `{prompt, default_prompt, is_custom, max_prompt_length}`; PUT consumes `{prompt: str}`; DELETE clears customization.
- [x] Write API tests for persistence, isolation, validation, authentication/origin, fallback precedence and snapshot stability.
- [x] Run `.venv/bin/python manage.py test tests.test_prompt_preferences --settings=config.settings.test`; confirm missing endpoint failures.
- [x] Implement preference model, migration, validation, endpoints, shared resolution, and API documentation.
- [x] Run preference and meeting-context tests; expect all passing.

### Task 2: Save/restore interface
**Files:** `apps/transcriptions/templates/transcriptions/index.html`, `static/transcriptions/app.js` under the transcriptions app, `tests/frontend.test.cjs`.
**Interfaces:** Consume Task 1's preference response; retain saved prompt separately from application defaults.
- [x] Extend frontend server fixture and add tests for saving, restoring, resets, errors, pending saves, and account switching.
- [x] Run `node --test tests/frontend.test.cjs`; confirm new behavior fails before implementation.
- [x] Add labeled native buttons, live status/error messages, preference loading, and abort/generation guards.
- [x] Run frontend tests; expect all passing.

### Task 3: Verification and review
- [x] Run full Django and Node test suites, migration drift check, and Django system checks.
- [x] Review diff for account privacy, API consistency, and existing job snapshot preservation.
- [x] Record verified results and deployment migration command.
