# Permanent provider deletion from admin

Approved: superusers can delete providers individually or in bulk, using Django's
standard confirmation. Deleted seeded Gemini must stay deleted across restarts.

## Behavior
- Protect the current default; choose another enabled default first, consistent
  with the existing rule for disabling the default.
- Protect providers referenced by queued/processing/cancelling jobs or by
  failed/cancelled recordings whose source still exists and is retryable.
  Include legacy missing/`env` provider references for the seeded Gemini entry.
- Completed transcripts and expired non-retryable job history remain intact.
- Recheck guards on confirmed deletion; bulk deletion is all-or-nothing.
- Persist `gemini_seed_deleted` in the existing singleton transcription settings
  after admin deletion of the seeded entry. Automatic startup seeding honors it.
  Ordinary manually configured Gemini providers remain available after suppression.
- Coordinate deletion, default selection, and final submission validation with
  the application's single-process provider lock so an upload cannot enqueue a
  deleted provider after its multipart validation has already succeeded.

## Approach
Extend the existing ModelAdmin and standard delete action rather than adding a
separate deletion screen. A singleton flag is sufficient for the one seeded provider;
retaining deleted provider records/credentials is unnecessary.

## Verification and runtime
Test confirmation, permissions/CSRF, default/job guards, bulk atomicity, preserved
history, permanent seeding suppression, and late upload validation. Run existing
provider/seeding suites and full checks. Deploy the reverted non-3.5 source cleanly;
reconcile the discarded native migration before applying the new deletion migration.
Do not delete any real provider records or commit without an explicit request.
