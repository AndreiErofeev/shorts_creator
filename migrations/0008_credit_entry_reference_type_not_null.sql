-- KAN-88 repair (decision D-C): AC2 ("credit_entry — ... reference type and id ...")
-- and ADR 0001 ("Every ledger entry carries an actor and a reference (Analysis,
-- Invite Link, or admin note)") both read reference_type as always-present, but the
-- column has been nullable since migrations/0002_credit_ledger.sql. Tighten it to
-- NOT NULL. reference_id stays nullable on purpose — an ad-hoc admin correction has
-- no upstream uuid to point at — only reference_type is being tightened.
--
-- 'admin_note' is the honest value for that ad-hoc case (the same term ADR 0001
-- already uses); src/vidrezo/domain/credit_ledger.py's ADMIN_NOTE_REFERENCE_TYPE
-- constant is the single source of truth for this literal — keep the two in sync
-- if it ever changes. Existing NULLs are backfilled to it before the column is
-- tightened, so this is valid against a table that already has rows.
--
-- migrations/0002's append-only trigger (credit_entry_no_update) refuses every
-- UPDATE unconditionally, including this migration's own backfill — so the
-- backfill has to run with that one trigger deliberately turned off, in the same
-- implicit transaction as the rest of this file (a multi-statement migration
-- runs as one simple-query message, hence one transaction, so this can't land
-- half-applied with the trigger left off).

ALTER TABLE credit_entry DISABLE TRIGGER credit_entry_no_update;

UPDATE credit_entry SET reference_type = 'admin_note' WHERE reference_type IS NULL;

ALTER TABLE credit_entry ENABLE TRIGGER credit_entry_no_update;

ALTER TABLE credit_entry ALTER COLUMN reference_type SET NOT NULL;
