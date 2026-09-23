-- KAN-94: Segmentation into scored Candidates, ranked globally across transcript chunks.

-- 0012's header deferred model/prompt_version/critic/rerun_count to "slice 07" and 0014
-- (KAN-93) shipped without them; KAN-94 owns them (D7). Nullable: not known until the
-- Analysis Job's segmentation phase actually runs -- confirm-time never sets them. No
-- rerun_count: Segmentation Re-run is a later slice, and a column nothing writes yet is
-- exactly the state-machine mistake domain/analysis.py's own comment warns against.
ALTER TABLE analysis ADD COLUMN model text;
ALTER TABLE analysis ADD COLUMN prompt_version text;
ALTER TABLE analysis ADD COLUMN critic_enabled boolean;

-- D2: start/end/dur are the raw quote-to-word-timestamp match, WITHOUT the 0.15s pad --
-- that pad, the duration clamp+retry, overlap dedupe, pause snap and scene-change snap
-- are the guard chain (KAN-95), applied on top of these values, never overwriting them.
-- match_start_ratio/match_end_ratio are the difflib ratios (KAN-13 prototype's
-- find_quote) recording how the quote match itself went -- "quote" when it matched
-- above threshold, "line" when it fell back to the line boundary.
-- KAN-95 repurposes `snap`: no longer "quote/quote" match provenance (that lives in
-- match_start_ratio/match_end_ratio above) -- it is now a "<start-guards>/<end-guards>"
-- summary of which guards actually moved each boundary (e.g.
-- "none/word_snap+duration_clamp"; engine/segmentation.py's summarize_guard_moves).
-- guard_moves is KAN-95's own full provenance column (before/after/delta per guard
-- move), empty only until the guard chain first runs against a Candidate.
-- score is never read by any route the creator can reach (AC2) -- only tier_for(), a
-- domain function reading config thresholds, derives what the API returns.
CREATE TABLE candidate (
    id                 uuid PRIMARY KEY,
    analysis_id        uuid NOT NULL REFERENCES analysis (id) ON DELETE CASCADE,
    chunk_index        integer NOT NULL CHECK (chunk_index >= 0),
    rank               integer NOT NULL CHECK (rank > 0),
    -- Chunk-local: each chunk's own build_lines() numbers its lines from 0, so these
    -- are only meaningful together with chunk_index above -- do not compare
    -- start_line_idx/end_line_idx across candidates from different chunks directly.
    start_line_idx     integer NOT NULL CHECK (start_line_idx >= 0),
    end_line_idx       integer NOT NULL CHECK (end_line_idx >= start_line_idx),
    title              text NOT NULL,
    reason             text NOT NULL,
    score              integer NOT NULL CHECK (score BETWEEN 0 AND 100),
    start_quote        text NOT NULL,
    end_quote          text NOT NULL,
    start_seconds      double precision NOT NULL,
    end_seconds        double precision NOT NULL CHECK (end_seconds > start_seconds),
    match_start_ratio  double precision NOT NULL,
    match_end_ratio    double precision NOT NULL,
    snap               text NOT NULL,
    -- CONTEXT.md Candidate: "States: proposed, kept, rejected." KAN-94 only ever writes
    -- 'proposed' -- Review (a later slice) is what moves a Candidate to kept/rejected.
    state              text NOT NULL DEFAULT 'proposed' CHECK (state IN ('proposed', 'kept', 'rejected')),
    model              text NOT NULL,
    prompt_version     text NOT NULL,
    -- null when the critic did not run (off by default, D3); a jsonb object recording
    -- which boundary extended, which was proposed-and-rejected, when it did.
    critic_verdict     jsonb,
    guard_moves        jsonb NOT NULL DEFAULT '[]'::jsonb,
    created_at         timestamptz NOT NULL,
    UNIQUE (analysis_id, rank)
);

CREATE INDEX candidate_analysis_rank_idx ON candidate (analysis_id, rank);
