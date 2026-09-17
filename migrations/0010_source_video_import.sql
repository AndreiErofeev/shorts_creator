-- KAN-91: URL import as an Import Job. A Source Video's origin is now upload or import
-- (platform + url) — D2. filename/declared_bytes/upload_id only ever apply to an upload,
-- platform/source_url only ever apply to an import; the pairing CHECK below makes that a
-- database fact, not just an API-level convention. blob_key is generated at create time
-- for both kinds (an import's worker writes its fetched bytes to the same key the row
-- already carries, same as an upload's presigned parts write to its key), so it stays
-- NOT NULL and needs no widening.
--
-- import_attempt is the append-only home for every import attempt (D3): it serves both
-- "queryable per platform" (AC7) and the monthly raw-GB cap (AC6, summed the same way
-- balance_for_account sums credit_entry — src/vidrezo/api/store.py). The spec's own
-- import_usage (account, month, bytes) is not built as a second table; this collapses
-- into the one fact.
--
-- Repair cycle 1, blocker 4: append-only was D3's own word, but nothing below enforced
-- it — a plain UPDATE/DELETE succeeded against it. Both AC6 (the monthly cap, keyed off
-- this table's SUM) and KAN-78's 25% trip-wire (keyed off outcome/platform/client) need
-- this evidence to be un-rewritable, so it gets the identical trigger shape credit_entry
-- already carries (migrations/0002_credit_ledger.sql) rather than a new pattern.
--
-- Known consequence (already true of credit_entry, KAN-88): a BEFORE DELETE trigger that
-- unconditionally RAISEs also fires on a cascade delete, so `DELETE FROM account` (or
-- `DELETE FROM source_video`) would now abort once that account/Source Video has any
-- import_attempt row. Checked against this codebase as it stands: there is no hard
-- DELETE of account or source_video anywhere in src/ — the decision log's own words are
-- "deletion keeps jobs and ledger under a tombstone id" (KAN-14), i.e. account deletion
-- is an UPDATE to status='tombstone', not a DELETE, so the FK's ON DELETE CASCADE is
-- inert today, identically to credit_entry's own long-standing (and equally untested)
-- exposure to this. If a future ticket builds spec story 9's literal "hard-deleted"
-- path, it will need to handle both tables' append-only triggers the same way
-- migrations/0008 handled credit_entry's for its own backfill (disable, act, re-enable)
-- — flagged here rather than discovered in KAN-108.

ALTER TABLE source_video DROP CONSTRAINT source_video_kind_check;
ALTER TABLE source_video ADD CONSTRAINT source_video_kind_check CHECK (kind IN ('upload', 'import'));

ALTER TABLE source_video ALTER COLUMN filename DROP NOT NULL;
ALTER TABLE source_video ALTER COLUMN declared_bytes DROP NOT NULL;
ALTER TABLE source_video ALTER COLUMN upload_id DROP NOT NULL;

ALTER TABLE source_video ADD COLUMN platform text;
ALTER TABLE source_video ADD COLUMN source_url text;

ALTER TABLE source_video ADD CONSTRAINT source_video_origin_check CHECK (
    (kind = 'upload' AND filename IS NOT NULL AND declared_bytes IS NOT NULL
        AND upload_id IS NOT NULL AND platform IS NULL AND source_url IS NULL)
    OR
    (kind = 'import' AND filename IS NULL AND declared_bytes IS NULL
        AND upload_id IS NULL AND platform IS NOT NULL AND source_url IS NOT NULL)
);

CREATE TABLE import_attempt (
    id               uuid PRIMARY KEY,
    source_video_id  uuid NOT NULL REFERENCES source_video (id) ON DELETE CASCADE,
    account_id       uuid NOT NULL REFERENCES account (id) ON DELETE CASCADE,
    platform         text NOT NULL,
    client           text NOT NULL,
    outcome          text NOT NULL CHECK (outcome IN ('succeeded', 'refused')),
    bytes_fetched    bigint NOT NULL DEFAULT 0,
    created_at       timestamptz NOT NULL
);

-- "queryable per platform" (AC7), newest first.
CREATE INDEX import_attempt_platform_idx ON import_attempt (platform, created_at DESC);
-- The monthly cap's own query: SUM(bytes_fetched) for one account within a date range.
CREATE INDEX import_attempt_account_created_idx ON import_attempt (account_id, created_at);

-- Append-only, enforced where the spec says the database is the only honest arbiter
-- (identical shape to credit_entry_append_only, migrations/0002_credit_ledger.sql): a
-- trigger that RAISEs, not a rule that silently swallows the write.
CREATE FUNCTION import_attempt_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'import_attempt is append-only: % is not permitted', TG_OP;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER import_attempt_no_update
    BEFORE UPDATE ON import_attempt
    FOR EACH ROW EXECUTE FUNCTION import_attempt_append_only();

CREATE TRIGGER import_attempt_no_delete
    BEFORE DELETE ON import_attempt
    FOR EACH ROW EXECUTE FUNCTION import_attempt_append_only();
