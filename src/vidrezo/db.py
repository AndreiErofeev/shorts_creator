"""The one place a `ConnectionPool`'s kwargs are decided (KAN-115).

`psycopg_pool` does not reset connection-level state (`autocommit`, in particular)
between checkouts on its own: a connection returned to the pool by one caller in
`autocommit=True` is handed to the next caller still in that state. Under
`autocommit=True`, `pg_advisory_xact_lock` acquires and releases on its own statement
and protects nothing that runs after it -- the exact silent defeat
`insert_credit_entry` guards against (`UnsafeConnectionForLedgerWrite`,
`api/store.py`). That guard stays as a backstop; this closes the leak at its source so
no call site has to remember to defend itself.

All three real pools (the API process, the worker process, the test suite) must call
`build_pool` rather than construct `ConnectionPool` directly, so the `reset=` kwarg
cannot drift between them.
"""

from __future__ import annotations

from typing import Any

from psycopg import Connection
from psycopg_pool import ConnectionPool


def _reset_connection_state(conn: Connection) -> None:
    """Runs synchronously on every return to the pool, after `psycopg_pool`'s own
    rollback (`ConnectionPool._reset_connection`) and before the connection is handed
    to the next `getconn()`. Must stay trivial and non-throwing: an exception here is
    swallowed by the pool, which discards and replaces the connection instead of
    propagating the error, and the pool asserts the connection is left IDLE afterwards
    -- closing it if not.

    The closed-connection guard is not defensive padding. `_reset_connection`'s own
    ACTIVE branch (a connection returned to the pool mid-operation -- a cancelled
    request, a timeout) calls `_close_connection(conn)` and then invokes `reset=` on
    the connection it just closed, with no state re-check in between. Assigning
    `autocommit` on a closed connection raises `OperationalError`, which the pool
    swallows by discarding and replacing a connection it would otherwise have reused:
    silent churn, not a reopened leak. There is nothing to reset on a connection that
    is going away.

    Safe for every state `pool.py` can hand it, which is IDLE or already-closed: the
    elif chain in `_reset_connection` resolves a returning connection (rolling back
    INTRANS/INERROR, closing on UNKNOWN or ACTIVE) before `reset=` is invoked. That is
    a property of how this is called, not of the function alone -- invoked directly on
    an open, mid-transaction connection it would raise `ProgrammingError`, since psycopg
    refuses an `autocommit` change inside a transaction. No caller but the pool exists,
    and no guard is added for a state the pool cannot produce.

    Scope is `autocommit` and nothing else, because `autocommit` is the only session
    state production code mutates. If anything here ever starts issuing session-level
    `SET`/`SET ROLE` (`search_path`, `statement_timeout`, ...), that leaks between
    checkouts too and this callback is where it would be reset.
    """
    if conn.closed:
        return
    conn.autocommit = False


def build_pool(conninfo: str, **kwargs: Any) -> ConnectionPool:
    """Constructs a `ConnectionPool` with this project's `reset=` behavior. `reset` is
    this function's to set; every other `ConnectionPool` kwarg (min_size, max_size,
    open, ...) passes through unchanged, defaulting `open` to `True` since every call
    site wants an already-open pool.
    """
    kwargs.setdefault("open", True)
    return ConnectionPool(conninfo, reset=_reset_connection_state, **kwargs)
