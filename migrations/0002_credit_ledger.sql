-- Credit Ledger (KAN-88): the append-only record a balance is derived from.
-- Charge and Refund entries arrive with slices 06/10; this slice only needs
-- Grant and Adjustment, written directly by tests/future admin code (no HTTP
-- route here — see KAN-109 for the admin surface).

CREATE TABLE credit_entry (
    id              uuid PRIMARY KEY,
    account_id      uuid NOT NULL REFERENCES account (id) ON DELETE CASCADE,
    kind            text NOT NULL CHECK (kind IN ('charge', 'refund', 'grant', 'adjustment')),
    -- Signed: positive raises the balance (grant, refund), negative lowers it
    -- (charge, a debiting adjustment). Never zero — a no-op entry proves nothing.
    amount          integer NOT NULL CHECK (amount <> 0),
    actor           text NOT NULL,
    reference_type  text,
    reference_id    uuid,
    note            text NOT NULL,
    created_at      timestamptz NOT NULL
);

-- Every rule must be readable from the history alone, so the balance is always
-- SUM(amount) at read time — there is deliberately no balance column anywhere.
CREATE INDEX credit_entry_account_idx ON credit_entry (account_id, created_at DESC);

-- Append-only, enforced where the spec says the database is the only honest
-- arbiter: a trigger that RAISEs, not a rule that silently swallows the write.
CREATE FUNCTION credit_entry_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'credit_entry is append-only: % is not permitted', TG_OP;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER credit_entry_no_update
    BEFORE UPDATE ON credit_entry
    FOR EACH ROW EXECUTE FUNCTION credit_entry_append_only();

CREATE TRIGGER credit_entry_no_delete
    BEFORE DELETE ON credit_entry
    FOR EACH ROW EXECUTE FUNCTION credit_entry_append_only();
