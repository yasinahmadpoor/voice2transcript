# Workspace section layout

Approved in conversation: reorganize the workspace into independent setup and
results columns, with a compact heading and optional configuration disclosures.

## Approach
Use a balanced workspace rather than a wizard or fully stacked desktop page:
frequent users can configure recordings and inspect results together. The setup
card stays in the first column; transcript and recent recordings share an
independent second-column stack. At tablet/mobile widths these follow DOM order.

## Sections and behavior
- Upload, selected recordings, and language remain visible.
- Group description and participants in collapsed Meeting context; show a concise
  description/participant summary without exposing context text in the summary.
- Rename Advanced prompt to Transcription instructions. Distinguish default,
  saved custom instructions, and unsaved per-batch edits in its collapsed summary.
- Model settings stays collapsed and summarizes provider/model selection.
- Keep the one Transcribe action beneath optional sections and show ready count.
- Keep transcript status, progress, editor, and exports in one card. Place history
  immediately beneath it, independent of setup expansion.
- Opening a recording explicitly brings the transcript heading into view/focus;
  polling and initial workspace loading preserve viewport and keyboard position.
- Collapsing disclosures preserves field values; validation opens the relevant
  section before focusing an invalid field. Reset/account switching clear summaries.
- Use the current theme tokens, >=44px controls, visible focus, reduced-motion
  support, and mobile 16px inputs. Preserve batch snapshot and account isolation.

## Implementation scope
Django template, existing CSS, app.js, MeetingContext, frontend regressions and
browser checks. No database or API changes. Changes remain uncommitted until asked.
