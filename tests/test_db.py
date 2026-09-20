"""KAN-115: `psycopg_pool` does not reset connection-level state (e.g. `autocommit`)
between checkouts on its own -- a caller that leaves a connection in `autocommit=True`
hands that state to whoever checks it out next. Under `autocommit=True`,
`pg_advisory_xact_lock` acquires and releases on its own statement, protecting nothing
that follows it: the exact silent defeat `insert_credit_entry` guards against
(`UnsafeConnectionForLedgerWrite`, `api/store.py`).

This is a pool-level test, not a route/JobRunner one, because it exercises
`vidrezo.db.build_pool` directly -- the single place all three real pools (API, worker,
tests) get their `reset=` kwarg from. A route-level test can only prove the symptom on
whichever call site it happens to exercise; this proves the cause, once, at the seam
that fixes it for all of them.
"""

from __future__ import annotations

from vidrezo.db import build_pool


class TestPoolResetsAutocommitBetweenCheckouts:
    def test_a_connection_left_in_autocommit_by_one_caller_comes_back_reset(
        self, database_url: str
    ) -> None:
        """min_size=max_size=1 forces the same physical connection to be reused, so this
        is deterministic rather than a timing-dependent flake."""
        with build_pool(database_url, min_size=1, max_size=1) as pool:
            with pool.connection() as conn:
                conn.autocommit = True  # simulate a caller that leaves the pool dirty

            with pool.connection() as conn:
                assert conn.autocommit is False
