-- KAN-93: word-timestamped transcription, detected/overridable language, derived chunking.

-- D2: the single source of truth for a Source Video's language. ASR fills it only while
-- it is NULL; the creator's correction (PATCH /source-videos/{id}) overwrites it and is
-- then passed to ASR as the hint, never overwritten by a later detection.
ALTER TABLE source_video ADD COLUMN language text;

-- D5: vendor_cost_cents (0001) was whole cents and written by nothing; at $0.00045/min
-- every real ASR job rounds to 0. Microcents = cents x 10,000. Written per attempt, as
-- each paid chunk lands, so a FAILED attempt still records what it spent.
ALTER TABLE job DROP COLUMN vendor_cost_cents;
ALTER TABLE job ADD COLUMN vendor_cost_microcents bigint NOT NULL DEFAULT 0
    CHECK (vendor_cost_microcents >= 0);

-- D6: one row per chunk, cached against the Analysis. Each chunk commits as it lands, so
-- a retry after chunk N fails pays only for chunks N.. (ADR 0001: "the retry skips paid
-- transcription"). Per chunk, not merged: segmentation runs per chunk and ranks globally
-- (spec-mvp.md Engine), so overlap duplicates stay in their own chunk for the seam guard.
-- `words` is a jsonb array of {text, start, end}, times absolute to the Source Video.
-- cost_source: "vendor" = the vendor's own reported cost, "config_rate" = rate x duration.
-- expires_at: from account.source_video_retention_days at write; no reaper yet.
CREATE TABLE transcript (
    analysis_id             uuid NOT NULL REFERENCES analysis (id) ON DELETE CASCADE,
    chunk_index             integer NOT NULL CHECK (chunk_index >= 0),
    start_seconds           double precision NOT NULL,
    end_seconds             double precision NOT NULL CHECK (end_seconds > start_seconds),
    language                text NOT NULL,
    words                   jsonb NOT NULL,
    vendor_cost_microcents  bigint NOT NULL CHECK (vendor_cost_microcents >= 0),
    cost_source             text NOT NULL CHECK (cost_source IN ('vendor', 'config_rate')),
    job_id                  uuid NOT NULL REFERENCES job (id),
    created_at              timestamptz NOT NULL,
    expires_at              timestamptz NOT NULL,
    PRIMARY KEY (analysis_id, chunk_index)
);
