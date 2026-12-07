# Provider Deletion Implementation Plan

**Goal:** Permanent individual/bulk deletion in admin without breaking pending jobs.
**Architecture:** Shared provider lock, focused deletion service, standard admin
confirmation/protected messages, and one durable singleton seed-suppression flag.
**Spec:** `docs/superpowers/specs/2026-12-07-provider-deletion-design.md`

## Tasks
- [x] Add failing tests covering confirmation and permissions, default/active/retry
  guards, legacy env references, completed history, bulk all-or-nothing, permanent
  startup suppression, and provider removal during an upload.
- [x] Add singleton flag/migration and seeding/management-command support.
- [x] Implement a deletion service, superuser delete permissions, guarded standard
  individual and bulk confirmation paths, and submission/default-selection locking.
- [x] Update provider documentation and the obsolete deletion-denied test assertion.
- [x] Run provider/seeding/full Django tests, migration consistency and diff checks.
- [x] Review the final changes and refresh the running service, preserving provider
  records and restoring a compatible default after the discarded native integration.

## Review focus
No secrets in confirmation/logs; protections apply to both individual and bulk
deletion and are rechecked after confirmation; seeded deletion cannot resurrect;
history remains available; concurrent final enqueue/default changes share a lock.

## Verification and deployment
- **148 Django tests pass**, including 36 focused deletion/provider/seeding tests.
  Migration consistency, system checks, and whitespace checks pass.
- Fresh read-only review found zero-padded provider references and SQLite WAL
  read-to-write upgrade races. Both were reproduced with failing tests and fixed.
  New submissions canonicalize provider IDs; historical padded IDs remain protected.
  Provider mutations reserve SQLite's writer before reads. A file-backed WAL
  subprocess regression verifies single and bulk deletion against queue writes.
- Permanent suppression is covered for both single and bulk seeded deletion;
  blocked bulk operations leave the marker and all selected providers untouched.
- Before deployment, created a private database backup in the persistent data
  volume. Restored original Gemini as default and disabled the discarded native
  provider without deleting its record. Reversed the leftover native migration
  using its existing image, then deployed a clean source image and applied
  `web.0012_provider_seed_deletion`.
- Live admin checks confirm Delete button, bulk delete action, confirmation page,
  and default-provider protection. No real provider was deleted. Health returns
  `{"ok":true}` at localhost:8000.
