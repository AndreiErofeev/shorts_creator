-- KAN-120: the reconciliation sweep re-enqueues a Job left `queued` with no queue message
-- (process died between commit and enqueue). reenqueued_at throttles it: a Job is eligible
-- again only once COALESCE(reenqueued_at, queued_at) is older than the threshold, so a
-- merely slow message costs at most one duplicate per threshold, never one per sweep.
ALTER TABLE job ADD COLUMN reenqueued_at timestamptz;

CREATE INDEX job_queued_idx ON job (queued_at) WHERE status = 'queued';
