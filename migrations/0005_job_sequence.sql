-- KAN-89 (D2): queued_at alone is not a total order over job. Two Jobs can legitimately
-- share a queued_at — same caller-supplied `now` within one request, or plain wall-clock
-- resolution — so "ORDER BY queued_at DESC LIMIT 1" ties, and latest_job_for's answer (which
-- AC6's stage derivation depends on) is whichever row Postgres happens to hand back.
--
-- seq is assigned by Postgres itself and strictly increases with insertion order, so it is
-- both total (no two rows can share it) and correct as a tiebreaker (unlike `id`, a random
-- uuid4 with no relationship to insertion order). "queued_at DESC, seq DESC" therefore always
-- has exactly one answer.
ALTER TABLE job ADD COLUMN seq bigserial;

-- Keep the index that serves this query aligned with the order it now sorts by.
DROP INDEX job_reference_idx;
CREATE INDEX job_reference_idx ON job (reference_type, reference_id, queued_at DESC, seq DESC);
