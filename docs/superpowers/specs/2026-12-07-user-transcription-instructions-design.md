# Personal transcription instructions

Approved in conversation: each signed-in user can explicitly save transcription
instructions for future sessions and devices, or restore the application default.

## Approach
Use a database-backed one-to-one user preference. Browser-only storage would not
follow the account across devices; autosave would make experiments permanent.
An empty stored override inherits the current `API_DEFAULT_PROMPT`.

## Behavior
- Save instructions persists only the instructions, not meeting or model settings.
- Restore default immediately removes the override and restores the default text.
- New requests resolve explicit nonempty instructions, then the saved preference,
  then the application default. Empty request prompts retain existing fallback behavior.
- Preview and submission share the resolution rule. Existing job snapshots and
  retries remain immutable.
- Settings reset clears context and resets model settings, but loads the saved prompt.
- Preferences are session-authenticated, private, and cleared from browser state
  on account changes. Pending responses cannot populate another account's UI.
- Custom prompts preserve whitespace/Unicode but cannot be whitespace-only;
  saved instructions have a 20,000-character limit.

## Scope
Reuse Django models, API conventions, existing frontend controls and styles.
No new dependencies. Verify persistence, isolation, validation, resolution,
snapshot stability, frontend errors, and account-switch races.
