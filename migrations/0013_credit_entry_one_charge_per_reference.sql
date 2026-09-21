-- KAN-92 repair cycle 2: a database backstop for "at most one Charge per Analysis".
--
-- Until now that invariant lived only in application code -- the seed-2 advisory lock
-- plus the job_by_idempotency_key branch in confirm_analysis, in a single route. Every
-- other hard ledger invariant is deliberately enforced twice (KAN-88, decision D-A):
-- insert_credit_entry's own precondition AND a database rule no bypass can evade, be
-- that raw SQL, an admin re-run, or a future caller that skips the store's choke point.
-- The ledger is append-only, so a second Charge against one Analysis could never be
-- corrected -- only offset. This reapplies D-A's principle to the rule KAN-92 introduced.
--
-- Deliberately narrow, on both axes:
--   kind = 'charge'          -- refunds, grants and adjustments are unconstrained; several
--                               of any of them against one reference are legitimate.
--   reference_id IS NOT NULL -- an admin-note Charge points at no upstream object
--                               (ADMIN_NOTE_REFERENCE_TYPE, migrations/0008) and several
--                               such entries must stay possible.
--
-- NOT a UNIQUE constraint on the Analysis parameter tuple: a Source Video may legitimately
-- have several Analyses with identical parameters over time (CONTEXT.md), so constraining
-- those would forbid real work. The invariant is one Charge per Analysis ROW, not one
-- Analysis per parameter set -- idempotency of the latter stays the advisory lock's job.
CREATE UNIQUE INDEX credit_entry_one_charge_per_reference
    ON credit_entry (reference_type, reference_id)
    WHERE kind = 'charge' AND reference_id IS NOT NULL;
