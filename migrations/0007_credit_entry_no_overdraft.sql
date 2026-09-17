-- KAN-88 repair (decision D-A): the below-zero rule used to live only in the
-- Python function insert_credit_entry (src/vidrezo/api/store.py). Nothing in the
-- schema enforced it, so a raw INSERT issued directly on the store's own pool
-- connection — kind='adjustment', a large negative amount, no call through
-- insert_credit_entry at all — walked straight past the guard and drove the
-- balance negative. This adds a BEFORE INSERT row trigger that recomputes the
-- account's balance *including the new row* and RAISEs if it would go below
-- zero, so no INSERT reaches this table without passing the rule, regardless of
-- how it was issued.
--
-- This also closes the half of the KAN-88 concurrency exploit that comes from a
-- stale read: the trigger's SUM is evaluated at INSERT time from committed rows,
-- not from whatever balance some earlier Python-side read saw, so a write whose
-- precondition check ran against out-of-date data still gets checked against
-- reality right before it lands.
--
-- It does NOT replace the advisory lock added alongside insert_credit_entry's
-- guard. Under READ COMMITTED this trigger's SUM sees only committed rows: two
-- transactions each inserting, say, -6 against a balance of 10 can both run this
-- trigger before either commits, both see the pre-race balance of 10, both pass,
-- and both commit — landing at -2. The trigger stops bypass and stale reads; the
-- lock stops a genuine race between two transactions that are each, individually,
-- checking honestly. Both layers stay. See tests/test_credit_ledger.py for a
-- reproduction of this exact gap, run with the lock deliberately not in the path.
--
-- Keep the existing Python guard too (do not delete it and rely on this trigger
-- alone): it produces BalanceWouldGoNegative with the configured, user-facing
-- message on the normal path, cheaply, without a round trip to find out. This
-- trigger is the backstop for what that guard cannot see — a caller that never
-- went through it.
--
-- The refusal message is user-visible copy and lives in defaults.toml
-- (server.credit_ledger.adjustment_below_zero_message) — the house rule keeps
-- user-visible strings out of code, and a PL/pgSQL trigger cannot read that file
-- regardless, so this does not duplicate the sentence here. It raises with a
-- custom SQLSTATE instead of message text a caller would have to pattern-match:
-- 'VR001'. PostgreSQL's own error classes (see the errcodes appendix) are either
-- two digits or a short, specific list of letter/digit combinations it has
-- already claimed (P0, XX, HV, F0, ...) — none of them a bare two-letter class
-- like 'VR' — so a project-prefixed class is the lowest-collision choice the
-- allowed format (five digits/upper-case-ASCII-letters, not ending in '000')
-- gives without an officially reserved range, which PostgreSQL's docs don't
-- define. src/vidrezo/domain/credit_ledger.py's BELOW_ZERO_SQLSTATE constant is
-- the single source of truth for this literal; keep the two in sync if it ever
-- changes. insert_credit_entry catches it and raises BalanceWouldGoNegative with
-- the config-sourced message, exactly as it does on the normal (Python-guard)
-- path — a caller of that function cannot tell which layer refused the write.

CREATE FUNCTION credit_entry_reject_overdraft() RETURNS trigger AS $$
DECLARE
    -- bigint, not integer: amount is int4, but SUM(int4) widens to bigint (see
    -- balance_for_account and TestGrant's large-balance test) — a plain `integer`
    -- here would overflow on exactly the accounts large enough to need widening.
    projected_balance bigint;
BEGIN
    SELECT COALESCE(SUM(amount), 0) + NEW.amount
      INTO projected_balance
      FROM credit_entry
     WHERE account_id = NEW.account_id;

    IF projected_balance < 0 THEN
        RAISE EXCEPTION 'credit_entry: this write would take account % below zero',
            NEW.account_id
            USING ERRCODE = 'VR001';
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER credit_entry_no_overdraft
    BEFORE INSERT ON credit_entry
    FOR EACH ROW EXECUTE FUNCTION credit_entry_reject_overdraft();
