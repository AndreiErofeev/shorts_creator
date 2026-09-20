-- KAN-92: Analysis quote and confirmation charge. Minimal schema (D1): the Charge
-- ADR 0001 says must reference "the Analysis" needs a real row to point at, not just
-- the enqueued Job. Only what this slice writes — model, prompt_version, critic on/off,
-- rerun_count (spec-mvp.md's eventual shape) belong to slice 07/KAN-93 and must not be
-- added here.

CREATE TABLE analysis (
    id                uuid PRIMARY KEY,
    account_id        uuid NOT NULL REFERENCES account (id) ON DELETE CASCADE,
    source_video_id   uuid NOT NULL REFERENCES source_video (id) ON DELETE CASCADE,
    -- The confirmed window and preset label (AC2): lo/hi are already clamped to the
    -- absolute bounds by the time this is written, never the raw request values.
    preset            text NOT NULL,
    clip_lo_seconds   integer NOT NULL CHECK (clip_lo_seconds > 0),
    clip_hi_seconds   integer NOT NULL CHECK (clip_hi_seconds >= clip_lo_seconds),
    candidate_count   integer NOT NULL CHECK (candidate_count > 0),
    -- Single value today (D1): confirmed-and-charged, not yet picked up by the
    -- pipeline (slice 07/KAN-93). Do not add states nothing sets.
    state             text NOT NULL DEFAULT 'confirmed' CHECK (state IN ('confirmed')),
    created_at        timestamptz NOT NULL
);

CREATE INDEX analysis_source_video_idx ON analysis (source_video_id, created_at DESC);
