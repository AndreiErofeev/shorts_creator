from __future__ import annotations

import psycopg

from vidrezo.api import store
from vidrezo.domain.invite_link import identity_key_for

EMAIL = "existing@example.com"


def _pending_redemption(client, make_account, create_invite_link) -> str:
    make_account(EMAIL)
    link_id = create_invite_link(credit_grant_amount=40)
    client.post(f"/invite/{link_id}/redeem", json={"email": EMAIL})
    return identity_key_for(EMAIL)


def _pending_count(pool, identity_key: str) -> int:
    with pool.connection() as conn:
        return conn.execute(
            "SELECT count(*) FROM invite_redemption WHERE identity_key = %s AND applied_at IS NULL",
            (identity_key,),
        ).fetchone()[0]


class _RivalBeforeSecondStatement:
    """Wraps the claimer's connection: before its second `execute`, runs `rival` to
    completion. Only a multi-statement claim has a gap for the rival to land in."""

    def __init__(self, conn, rival):
        self._conn = conn
        self._rival = rival
        self._executes = 0

    def execute(self, *args, **kwargs):
        self._executes += 1
        if self._executes == 2:
            self._rival()
        return self._conn.execute(*args, **kwargs)

    def __getattr__(self, name):
        return getattr(self._conn, name)


class TestClaimPendingRedemptionsIsAtomicWithoutThreads:
    """KAN-118: thread-free counterpart to
    test_invite_link.py::test_two_concurrent_completions_never_double_grant. Nested open
    transactions force the READ COMMITTED gap deterministically, as
    test_credit_ledger.py::test_the_trigger_alone_does_not_stop_a_true_concurrent_race
    does for the ledger. Holding one claim open while a second blocks on lock_timeout
    is not enough: a SELECT-then-mark-by-id claim blocks on the mark just the same."""

    def test_a_rival_committing_mid_claim_cannot_make_the_same_redemption_claimable_twice(
        self, client, make_account, create_invite_link, clean_database, clock
    ):
        """A SELECT-then-mark claim reads the row unclaimed, the rival claims and commits
        it, then the mark still returns it: both callers grant. The atomic UPDATE has no
        such gap, so exactly one caller ever gets the row."""
        identity_key = _pending_redemption(client, make_account, create_invite_link)
        rival_claims: list = []

        def rival():
            with clean_database.connection() as conn:
                conn.execute("SET lock_timeout = '200ms'")
                rival_claims.append(
                    store.claim_pending_redemptions(
                        conn, identity_key=identity_key, now=clock.now()
                    )
                )

        with clean_database.connection() as conn:

            def rival_or_defer():
                try:
                    rival()
                except psycopg.errors.LockNotAvailable:
                    pass  # claimer already holds the row; the rival retries after it commits

            claimer = _RivalBeforeSecondStatement(conn, rival_or_defer)
            claimed = store.claim_pending_redemptions(
                claimer, identity_key=identity_key, now=clock.now()
            )
        if not rival_claims:
            rival()

        assert len(claimed) + sum(len(c) for c in rival_claims) == 1
        assert _pending_count(clean_database, identity_key) == 0
