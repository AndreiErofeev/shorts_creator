-- KAN-99: no partial Refund through any path (ADR 0001: "Partial refunds ... were
-- rejected"). A Refund against an Analysis must be exactly minus that Analysis's Charge;
-- one with no Charge to reverse is refused too. The route and the runner already compute
-- it from the Charge; this is the backstop for any other writer (0016's style).
CREATE FUNCTION credit_entry_refund_reverses_whole_charge() RETURNS trigger AS $$
BEGIN
    IF NEW.kind = 'refund' AND NEW.reference_type = 'analysis'
       AND NOT EXISTS (
           SELECT 1 FROM credit_entry
           WHERE kind = 'charge' AND reference_type = 'analysis'
             AND reference_id = NEW.reference_id AND amount = -NEW.amount
       ) THEN
        RAISE EXCEPTION 'credit_entry: a Refund of Analysis % must reverse its whole Charge',
            NEW.reference_id
            USING ERRCODE = 'VR003';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- Named to fire after 0016's credit_entry_refund_needs_failed_analysis (triggers fire in
-- name order), so that refusal keeps its own SQLSTATE.
CREATE TRIGGER credit_entry_refund_whole_charge
    BEFORE INSERT ON credit_entry
    FOR EACH ROW EXECUTE FUNCTION credit_entry_refund_reverses_whole_charge();
