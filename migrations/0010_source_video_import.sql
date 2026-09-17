-- KAN-91: URL import as an Import Job. A Source Video's origin is now upload or import
-- (platform + url) — D2. filename/declared_bytes/upload_id only ever apply to an upload,
-- platform/source_url only ever apply to an import; the pairing CHECK below makes that a
-- database fact, not just an API-level convention. blob_key is generated at create time
-- for both kinds (an import's worker writes its fetched bytes to the same key the row
-- already carries, same as an upload's presigned parts write to its key), so it stays
-- NOT NULL and needs no widening.
--
-- import_attempt is the append-only-by-convention home for every import attempt (D3): it
-- serves both "queryable per platform" (AC7) and the monthly raw-GB cap (AC6, summed the
-- same way balance_for_account sums credit_entry — src/vidrezo/api/store.py:253-258). The
-- spec's own import_usage (account, month, bytes) is not built as a second table; this
-- collapses into the one fact. No DB-level immutability trigger (unlike credit_entry,
-- migrations/0002/0007): this table backs founder instrumentation and a soft cap, not
-- money, so the stricter defence-in-depth credit_entry needs is not repeated here.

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
