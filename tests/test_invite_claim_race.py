from __future__ import annotations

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
    """Runs `rival` to completion just before the claimer's second statement."""

    def __init__(self, conn, rival):
        self._conn = conn
        self._rival = rival
        self.executes = 0

    def execute(self, *args, **kwargs):
        self.executes += 1
        if self.executes == 2:
            self._rival()
        return self._conn.execute(*args, **kwargs)

    def cursor(self, *args, **kwargs):
        raise AssertionError("claim moved to cursors; this wrapper can no longer see it")

    def __getattr__(self, name):
        return getattr(self._conn, name)


class TestClaimPendingRedemptionsIsAtomicWithoutThreads:
    """Thread-free twin of test_two_concurrent_completions_never_double_grant. A
    lock_timeout shape (one claim held open, a second blocks) can't catch
    SELECT-then-mark: both versions block on the row lock."""

    def test_a_rival_committing_mid_claim_cannot_make_the_same_redemption_claimable_twice(
        self, client, make_account, create_invite_link, clean_database, clock
    ):
        identity_key = _pending_redemption(client, make_account, create_invite_link)
        rival_claims: list = []

        def rival():
            with clean_database.connection() as conn:
                conn.execute("SET lock_timeout = '200ms'")  # fail, not hang, if ever blocked
                rival_claims.append(
                    store.claim_pending_redemptions(
                        conn, identity_key=identity_key, now=clock.now()
                    )
                )

        with clean_database.connection() as conn:
            claimer = _RivalBeforeSecondStatement(conn, rival)
            claimed = store.claim_pending_redemptions(
                claimer, identity_key=identity_key, now=clock.now()
            )
        if not rival_claims:
            rival()

        assert len(claimed) + len(rival_claims[0]) == 1
        assert _pending_count(clean_database, identity_key) == 0
        assert claimer.executes == 1  # tripwire: any second statement is a read-then-mark gap
