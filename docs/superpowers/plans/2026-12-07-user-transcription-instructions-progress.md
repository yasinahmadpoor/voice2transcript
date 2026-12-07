# Progress — personal transcription instructions

- Approved design: explicit saving and restore default; implementing inline in current user workspace.
- Pre-flight: API response names in Tasks 1 and 2 match; saved user prompt stays separate from shared default metadata.
- Decision: use the transcriptions app for the preference model so its existing migration/app-label conventions apply.
- Decision: cap saved prompts at 20,000 characters; retain existing per-request prompt limits for compatibility.
- Task 1 complete: preference tests observed failing before implementation; preference and meeting-context tests passed (17 tests).
- Task 2 complete: five new frontend tests observed failing before implementation; frontend suite passed (40 tests), including account-switch and draft-preservation races.
- Whole-feature review performed by a fresh read-only reviewer. Two important edge cases reproduced with failing frontend tests and fixed: Unicode code-point length validation and stale preference GET errors after account switching.
- Optional review suggestion: more exhaustive OpenAPI response annotations; existing response metadata is valid and describes all returned fields.
- Deployment: include migration `web.0011_user_transcription_preferences`; the default local database has all migrations pending, so deployment migration is left to the normal setup/startup workflow.
- Final verification: 135 Django tests and 46 Node tests pass; Django checks, JavaScript syntax check, migration drift check, and `git diff --check` pass. Deploy with `uv run --locked python manage.py migrate` in the application's configured environment.
