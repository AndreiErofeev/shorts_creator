-- KAN-90: Invite Links and tester onboarding. Number 0011, not 0009: 0009 was reserved
-- before KAN-91 shipped 0010 to main; a gap-filling 0009 would sort after 0010 in an
-- already-migrated database but before it in a fresh one (glob + sorted() is the whole
-- migration runner, see tests/conftest.py's `pool` fixture and README.md). A monotonic
-- number keeps one order everywhere. Nothing here depends on anything 0010 creates.
--
-- account is untouched: retention already lives there (migrations/0001) and D13's
-- "last write wins" is just an UPDATE to those two columns, so no new account column is
-- needed. account.email also stays NOT NULL UNIQUE — simulating "deletion" for AC5's own
-- test only requires overwriting the tombstoned row's email with a per-account
-- placeholder (frees the real address without ever nulling anything), so no schema
-- change was needed there either.

-- Spec: a string-keyed set, (account_id, name) — one recognized name today ("hooks"),
-- unrecognized names ignored by both UIs (decision log KAN-19). No feature_flag row
-- existed before this ticket; nothing reads or writes it yet outside invite redemption.
CREATE TABLE feature_flag (
    account_id  uuid NOT NULL REFERENCES account (id) ON DELETE CASCADE,
    name        text NOT NULL,
    created_at  timestamptz NOT NULL,
    PRIMARY KEY (account_id, name)
);

-- The founder's onboarding profile: Credit Grant amount, Retention Policy, initial
-- Feature Flags, max uses, expiry (ticket). credit_grant_amount > 0 is a database
-- backstop for D12 (the store op that creates a link refuses a non-positive amount
-- before this is ever reached) — defence in depth, same shape as credit_entry's own
-- kind/sign CHECK (migrations/0004) backstopping insert_credit_entry's Python guard.
-- redemption_count <= max_uses is the same style of backstop for the atomic
-- redemption_count increment in store.claim_invite_link_use.
CREATE TABLE invite_link (
    id                           uuid PRIMARY KEY,
    credit_grant_amount          integer NOT NULL CHECK (credit_grant_amount > 0),
    source_video_retention_days  integer NOT NULL,
    clip_retention_days          integer NOT NULL,
    feature_flags                text[] NOT NULL DEFAULT '{}',
    max_uses                     integer NOT NULL CHECK (max_uses > 0),
    redemption_count             integer NOT NULL DEFAULT 0 CHECK (redemption_count >= 0),
    expires_at                   timestamptz NOT NULL,
    created_at                   timestamptz NOT NULL,
    CHECK (redemption_count <= max_uses)
);

-- AC5's redemption identity key (D10): the SHA-256 hex digest of the normalised email,
-- deliberately carrying NO foreign key to account — an account's row (and its id)
-- persist through tombstoning today, but this table must also stay correct if a future
-- ticket ever adds a true hard DELETE of account (spec story 9), whose ON DELETE CASCADE
-- would otherwise wipe the very record AC5 needs to survive that. UNIQUE
-- (invite_link_id, identity_key) is one constraint doing two jobs: it is AC3's "one
-- redemption per account per Invite Link" (an account *is* an email here, D9) and AC5's
-- anti-farming ceiling (delete, re-register the same email, redeem again collides on the
-- same identity_key regardless of the new account's id) at once.
-- applied_at (repair cycle 2, Item 4/5): NULL means grant/Retention Policy/Feature Flags
-- have not landed yet — an existing-account redemption (Item 4's takeover fix) is
-- recorded here at redemption time but stays pending until the emailed magic link
-- proves mailbox ownership (store.claim_pending_redemptions). Non-NULL from the moment
-- of redemption for a brand-new account, whose grant/retention/flags apply immediately.
-- Amending this table rather than adding 0012: the branch is unmerged and nothing has
-- applied 0011 yet (same call as KAN-91's 0010 amendment) — the monotonic-number
-- reasoning above applies to shipped migrations only.
CREATE TABLE invite_redemption (
    id              uuid PRIMARY KEY,
    invite_link_id  uuid NOT NULL REFERENCES invite_link (id) ON DELETE CASCADE,
    identity_key    text NOT NULL,
    applied_at      timestamptz NULL,
    created_at      timestamptz NOT NULL,
    UNIQUE (invite_link_id, identity_key)
);
