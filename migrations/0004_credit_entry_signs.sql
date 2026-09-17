-- KAN-88 repair (defect 1): a kind's sign should be unfalsifiable, not merely a
-- convention the application layer happens to follow. Grant and refund always raise
-- the balance; charge always lowers it. Adjustment is the one kind that legitimately
-- goes either way (a correction can add back or take away), so it is deliberately
-- left unconstrained here — insert_credit_entry's below-zero guard is what governs
-- how far down an Adjustment (or, now, a negative Grant/Refund attempt) can go.
-- 0003 is a parallel ticket's migration; this one is 0004 on purpose.

ALTER TABLE credit_entry
    ADD CONSTRAINT credit_entry_kind_sign_check
    CHECK (
        (kind IN ('grant', 'refund') AND amount > 0)
        OR (kind = 'charge' AND amount < 0)
        OR (kind = 'adjustment')
    );
