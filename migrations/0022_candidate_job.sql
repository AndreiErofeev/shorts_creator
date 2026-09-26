-- KAN-105: the Job attempt that produced each Candidate -- the Analysis Job or a
-- Segmentation Re-run Job. The runner settles a Re-run from its own Candidates (none =
-- failed, allowance untouched), as it settles an Analysis from the Analysis's. Nullable:
-- rows written before this migration have no recorded producer.
ALTER TABLE candidate ADD COLUMN job_id uuid REFERENCES job (id) ON DELETE SET NULL;

CREATE INDEX candidate_job_idx ON candidate (job_id);

-- Re-runs of one Analysis, counted against server.analysis.max_segmentation_reruns.
CREATE INDEX job_segmentation_rerun_idx ON job (reference_id)
    WHERE kind = 'segmentation_rerun';
