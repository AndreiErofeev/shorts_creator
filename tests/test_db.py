"""KAN-115: `psycopg_pool` does not reset connection-level state (e.g. `autocommit`)
between checkouts on its own -- a caller that leaves a connection in `autocommit=True`
hands that state to the next caller that checks it out. Under `autocommit=True`,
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

from unittest.mock import MagicMock

from vidrezo.db import _reset_connection_state, build_pool


class TestPoolResetsAutocommitBetweenCheckouts:
    def test_a_connection_left_in_autocommit_by_one_caller_comes_back_reset(
        self, database_url: str
    ) -> None:
        """min_size=max_size=1 forces the same physical connection to be reused, so this
        is deterministic rather than a timing-dependent flake. Pinned with backend_pid,
        not just asserted in a docstring: with only one connection in the pool this is
        the only candidate psycopg could hand back, but comparing the actual Postgres
        backend process id closes the gap between "the pool has no other connection to
        give" and "this test actually observed reuse of the same physical connection"
        -- if a future psycopg_pool version ever grew a connection under contention
        despite max_size=1, this would catch it silently passing for the wrong reason.
        """
        with build_pool(database_url, min_size=1, max_size=1) as pool:
            with pool.connection() as conn:
                first_backend_pid = conn.info.backend_pid
                conn.autocommit = True  # simulate a caller that leaves the pool dirty

            with pool.connection() as conn:
                assert conn.info.backend_pid == first_backend_pid  # genuinely reused
                assert conn.autocommit is False


class TestFreshConnectionsNeedNoResetToStartSafe:
    """The `reset=` callback runs on RETURN (`ConnectionPool._return_connection` ->
    `_reset_connection`, `pool.py`), never on creation. So it cannot be what protects a
    connection nobody has returned yet -- either the very first checkout of a freshly
    opened pool, or a brand-new connection the pool opens to backfill one it just
    discarded (`pool.py`'s `AddConnection` task, which only ever runs `configure=`, not
    `reset=`). What actually protects both cases is that `psycopg.Connection`'s own
    default is `autocommit=False`, and `build_pool` passes no `configure=`/autocommit
    override that would change it. These tests pin that composition directly rather
    than leaving it as an unverified assumption riding on psycopg's default staying
    what it is today.
    """

    def test_the_first_checkout_of_a_freshly_opened_pool_is_not_autocommit(
        self, database_url: str
    ) -> None:
        with build_pool(database_url, min_size=1, max_size=1) as pool:
            with pool.connection() as conn:
                assert conn.autocommit is False

    def test_a_connection_that_replaces_a_discarded_one_is_not_autocommit(
        self, database_url: str
    ) -> None:
        """Forces the backfill path: closing the connection while checked out leaves it
        in `TransactionStatus.UNKNOWN` on return, which `_reset_connection` treats as
        broken -- discarded and replaced with a newly opened connection
        (`pool.py:_return_connection`), never touched by `reset=` at all. Confirms the
        replacement is a genuinely different backend (not the same one somehow revived)
        and still not autocommit.
        """
        with build_pool(database_url, min_size=1, max_size=1) as pool:
            with pool.connection() as conn:
                first_backend_pid = conn.info.backend_pid
                conn.close()  # simulate a connection that died / was discarded

            with pool.connection() as conn:
                assert conn.info.backend_pid != first_backend_pid  # a new physical conn
                assert conn.autocommit is False


class TestRealPoolsRouteThroughBuildPool:
    """The whole point of KAN-115 was that fixing only `tests/conftest.py` would leave
    production unfixed -- `api/main.py` and `workers/wiring.py` each build a real
    `ConnectionPool`. These assert, behaviourally rather than by inspecting source text,
    that both call sites get their pool from `vidrezo.db.build_pool` and would fail the
    moment either reverted to constructing `ConnectionPool` directly (proven below by
    running them against KAN-115's parent commit, where they raise `AttributeError`
    trying to patch a name that commit never imports).
    """

    def test_the_worker_pool_is_built_through_build_pool(self, monkeypatch) -> None:
        from vidrezo.workers import wiring

        monkeypatch.setenv("VIDREZO_DATABASE_URL", "postgresql://irrelevant/db")
        sentinel = MagicMock(name="pool-sentinel")
        mock_build = MagicMock(return_value=sentinel)
        monkeypatch.setattr(wiring, "build_db_pool", mock_build)

        result = wiring.build_pool()

        mock_build.assert_called_once_with(
            "postgresql://irrelevant/db", min_size=1, max_size=2
        )
        assert result is sentinel

    def test_the_api_pool_is_built_through_build_pool(self, monkeypatch) -> None:
        monkeypatch.setenv("VIDREZO_DATABASE_URL", "postgresql://irrelevant/db")
        monkeypatch.setenv(
            "VIDREZO_QUEUE_URL", "https://sqs.us-east-1.amazonaws.com/123456789012/q"
        )
        monkeypatch.setenv(
            "VIDREZO_DEAD_LETTER_QUEUE_URL",
            "https://sqs.us-east-1.amazonaws.com/123456789012/dlq",
        )
        monkeypatch.setenv("VIDREZO_MEDIA_BUCKET", "test-bucket")
        monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
        monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
        monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")

        from vidrezo.api import main

        sentinel = MagicMock(name="pool-sentinel")
        mock_build = MagicMock(return_value=sentinel)
        monkeypatch.setattr(main, "build_pool", mock_build)

        app = main.build_app()

        mock_build.assert_called_once_with("postgresql://irrelevant/db")
        assert app.state.pool is sentinel


class TestResetCallbackToleratesEveryConnectionState:
    """`psycopg_pool` swallows any exception `reset=` raises and silently discards and
    replaces the connection (`ConnectionPool._reset_connection`, `pool.py`) -- so a
    callback that throws still "looks fine" while quietly churning connections instead
    of reusing them. `_reset_connection_state`'s docstring claims it "must stay trivial
    and non-throwing"; these pin that claim against the two states the pool actually
    invokes it in.
    """

    def test_the_callback_tolerates_a_connection_closed_out_from_under_it(
        self, database_url: str
    ) -> None:
        """Not hypothetical: `_reset_connection`'s own ACTIVE branch ("Connection
        returned during an operation... just close it") calls
        `self._close_connection(conn)` and then unconditionally calls `self._reset(conn)`
        on the connection it just closed, with no state re-check in between -- so a
        connection returned to the pool mid-operation (a cancelled request, a timeout)
        drives exactly this path in production.

        Regression test, not a smoke test: `conn.autocommit = False` raises
        `psycopg.OperationalError` on an already-closed connection, so this fails the
        moment the `if conn.closed` guard is removed from `_reset_connection_state`.
        Exercised directly rather than through pool internals that are awkward to force
        deterministically.
        """
        with build_pool(database_url, min_size=1, max_size=1) as pool:
            with pool.connection() as conn:
                conn.close()
                _reset_connection_state(conn)  # documented as non-throwing; must be

    def test_a_closed_connection_is_left_closed_rather_than_revived(
        self, database_url: str
    ) -> None:
        """The guard returns early; it must not reach for the connection in any other
        way. Pins that tolerating a closed connection means leaving it alone, so a
        future "helpful" reconnect cannot creep in behind the same green test.
        """
        with build_pool(database_url, min_size=1, max_size=1) as pool:
            with pool.connection() as conn:
                conn.close()
                _reset_connection_state(conn)
                assert conn.closed

    def test_the_callback_tolerates_the_idle_connection_the_pool_actually_hands_it(
        self, database_url: str
    ) -> None:
        """The state `_reset_connection_state` is actually invoked on by the pool's own
        normal flow (IDLE, or INTRANS/INERROR after `pool.py` has already rolled it
        back to IDLE) is safe today -- pinned here as a contrast to the closed-connection
        case above, so a future change to the callback has a passing baseline to keep
        green rather than only a known-broken one.
        """
        with build_pool(database_url, min_size=1, max_size=1) as pool:
            with pool.connection() as conn:
                conn.execute("SELECT 1")
                conn.commit()  # `pool.py` always brings a returning conn to IDLE
                # (commit/rollback) before invoking `reset=` -- mirror that ordering
                # rather than calling the callback mid-transaction, a state the real
                # flow never hands it.
                _reset_connection_state(conn)  # must not raise
                assert conn.autocommit is False
