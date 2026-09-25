-- KAN-96: Analysis failure, automatic Refund, retry. spec-mvp.md "Money and state
-- integrity" constraints 2 and 3; ADR 0001.

-- The Analysis's own terminal outcome. `failure_reason` separates "Segmentation ran and
-- found nothing" (no_candidates -- the only kind that counts toward withdrawing the retry
-- CTA, D-96b) from a Job that died (error, DLQ included); both refund.
ALTER TABLE analysis DROP CONSTRAINT analysis_state_check;
ALTER TABLE analysis ADD CONSTRAINT analysis_state_check
    CHECK (state IN ('confirmed', 'succeeded', 'failed'));
ALTER TABLE analysis ADD COLUMN failure_reason text
    CHECK (failure_reason IN ('no_candidates', 'error'));
ALTER TABLE analysis ADD CONSTRAINT analysis_failure_reason_iff_failed
    CHECK ((state = 'failed') = (failure_reason IS NOT NULL));

-- A retry is a new Analysis, charged again (ADR 0001), pointing at the failure it
-- retries. One retry per failed Analysis: a double-submitted retry collides here and
-- charges once.
ALTER TABLE analysis ADD COLUMN retry_of uuid REFERENCES analysis (id) ON DELETE SET NULL;
CREATE UNIQUE INDEX analysis_one_retry_per_failure ON analysis (retry_of)
    WHERE retry_of IS NOT NULL;

-- F14: exactly one Refund per Analysis, arbitrated by the database. The task and a DLQ
-- redrive can both observe one failure; the second insert is refused here, not by an
-- `if`. Covers admin refunds too (ADR 0001: "allowed once per Analysis, even on success").
-- Same partial shape as 0013's one-charge index; admin-note entries (NULL id) stay free.
CREATE UNIQUE INDEX credit_entry_one_refund_per_reference
    ON credit_entry (reference_type, reference_id)
    WHERE kind = 'refund' AND reference_id IS NOT NULL;

-- Constraint 3: the JobRunner is the sole writer of the terminal transition. It marks its
-- own transaction with `SET LOCAL vidrezo.terminal_writer = 'job_runner'`; a handler's
-- connection never carries it, so a handler moving an Analysis out of `confirmed` is
-- refused. Terminal states are final for everyone.
CREATE FUNCTION analysis_terminal_by_job_runner() RETURNS trigger AS $$
BEGIN
    IF NEW.state IS DISTINCT FROM OLD.state THEN
        IF OLD.state <> 'confirmed'
           OR current_setting('vidrezo.terminal_writer', true) IS DISTINCT FROM 'job_runner' THEN
            RAISE EXCEPTION 'analysis %: % -> % is the JobRunner''s transition to write',
                OLD.id, OLD.state, NEW.state
                USING ERRCODE = 'VR002';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER analysis_terminal_transition
    BEFORE UPDATE ON analysis
    FOR EACH ROW EXECUTE FUNCTION analysis_terminal_by_job_runner();

-- ...and so is the failure -> Refund path: a non-admin Refund against an Analysis needs
-- that Analysis already `failed`, which only the runner can make it. Admin refunds
-- (actor 'admin:...') are ADR 0001's manual path and allowed on any Analysis.
CREATE FUNCTION credit_entry_refund_needs_failed_analysis() RETURNS trigger AS $$
BEGIN
    IF NEW.kind = 'refund' AND NEW.reference_type = 'analysis'
       AND NEW.actor NOT LIKE 'admin:%'
       AND NOT EXISTS (
           SELECT 1 FROM analysis WHERE id = NEW.reference_id AND state = 'failed'
       ) THEN
        RAISE EXCEPTION 'credit_entry: an automatic Refund needs Analysis % to have failed',
            NEW.reference_id
            USING ERRCODE = 'VR002';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER credit_entry_refund_needs_failed_analysis
    BEFORE INSERT ON credit_entry
    FOR EACH ROW EXECUTE FUNCTION credit_entry_refund_needs_failed_analysis();
