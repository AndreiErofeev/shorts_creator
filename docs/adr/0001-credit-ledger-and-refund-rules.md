---
status: accepted
date: 2026-09-12
---

# Credit ledger with whole-Analysis charge and refund

Credits are the only thing testers spend, so the rules must be explainable from a Credit history alone. We decided: an account's balance is the sum of an append-only ledger (charge, refund, grant, adjustment), never negative; an Analysis is charged `ceil(source minutes)` the moment the user confirms it, so two confirmations cannot double-spend; automatic retries live inside one Analysis and write nothing; a failed Analysis writes exactly one refund; a retry by user or admin is a new Analysis charged again (net zero after the refund); admin refunds are allowed once per Analysis, even on success; Imports, Renders, re-renders and bounded Segmentation Re-runs are free. Partial refunds and a charge held through retries were rejected because neither can be read back from the ledger without knowing pipeline internals.

## Consequences

- Every ledger entry carries an actor and a reference (Analysis, Invite Link, or admin note); the admin "refund job" button is idempotent.
- Adjustments that would take a balance below zero are refused, not clamped.
- The transcript of a failed Analysis is kept so the retry skips paid transcription; that saving is ours, never a user-facing rule.
- Account deletion keeps ledger entries and jobs under an anonymous tombstone id; media and personal data are hard-deleted.
