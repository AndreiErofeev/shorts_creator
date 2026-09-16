"""Every SQL statement the API issues."""

from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from psycopg import Connection
from psycopg.types.json import Jsonb

from vidrezo.domain.credit_ledger import BalanceWouldGoNegative, CreditEntryKind, would_go_negative


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def account_id_for(conn: Connection, email: str) -> UUID | None:
    row = conn.execute(
        "SELECT id FROM account WHERE email = %s AND status = 'active'", (email,)
    ).fetchone()
    return row[0] if row else None


def insert_magic_link_token(
    conn: Connection, *, email: str, token: str, expires_at: datetime, now: datetime
) -> UUID:
    token_id = uuid4()
    conn.execute(
        "INSERT INTO magic_link_token (id, email, token_hash, expires_at, created_at)"
        " VALUES (%s, %s, %s, %s, %s)",
        (token_id, email, hash_token(token), expires_at, now),
    )
    return token_id


def insert_job(
    conn: Connection,
    *,
    kind: str,
    payload: dict[str, Any],
    reference_type: str | None = None,
    reference_id: UUID | None = None,
    now: datetime,
) -> UUID:
    job_id = uuid4()
    conn.execute(
        "INSERT INTO job (id, kind, status, payload, reference_type, reference_id, queued_at)"
        " VALUES (%s, %s, 'queued', %s, %s, %s, %s)",
        (job_id, kind, Jsonb(payload), reference_type, reference_id, now),
    )
    return job_id


def redeem_magic_link_token(conn: Connection, *, token: str, now: datetime) -> str | None:
    """Consume a token and return the address it was issued to, or None.

    Single-use is the UPDATE's own WHERE clause, so two redemptions race safely.
    """
    row = conn.execute(
        "UPDATE magic_link_token SET redeemed_at = %s"
        " WHERE token_hash = %s AND redeemed_at IS NULL AND expires_at > %s"
        " RETURNING email",
        (now, hash_token(token), now),
    ).fetchone()
    return row[0] if row else None


def insert_session(
    conn: Connection, *, account_id: UUID, token: str, expires_at: datetime, now: datetime
) -> UUID:
    session_id = uuid4()
    conn.execute(
        "INSERT INTO session (id, account_id, token_hash, expires_at, created_at)"
        " VALUES (%s, %s, %s, %s, %s)",
        (session_id, account_id, hash_token(token), expires_at, now),
    )
    return session_id


def account_for_session(conn: Connection, *, token: str, now: datetime) -> tuple[UUID, str] | None:
    row = conn.execute(
        "SELECT account.id, account.email FROM session"
        " JOIN account ON account.id = session.account_id"
        " WHERE session.token_hash = %s AND session.expires_at > %s AND account.status = 'active'",
        (hash_token(token), now),
    ).fetchone()
    return (row[0], row[1]) if row else None


def retention_for_account(conn: Connection, *, account_id: UUID) -> tuple[int, int] | None:
    row = conn.execute(
        "SELECT source_video_retention_days, clip_retention_days FROM account WHERE id = %s",
        (account_id,),
    ).fetchone()
    return (row[0], row[1]) if row else None


# --- Credit Ledger (KAN-88) -------------------------------------------------
# Append-only: the table itself refuses UPDATE/DELETE (migration 0002).
# Balance is never a stored column — every read here sums the ledger.


def balance_for_account(conn: Connection, *, account_id: UUID) -> int:
    row = conn.execute(
        "SELECT COALESCE(SUM(amount), 0) FROM credit_entry WHERE account_id = %s",
        (account_id,),
    ).fetchone()
    return row[0]


def entries_for_account(conn: Connection, *, account_id: UUID) -> list[tuple]:
    """The ledger history for an account, newest first — every rule must read from this alone."""
    return conn.execute(
        "SELECT id, kind, amount, actor, reference_type, reference_id, note, created_at"
        " FROM credit_entry WHERE account_id = %s ORDER BY created_at DESC",
        (account_id,),
    ).fetchall()


def insert_credit_entry(
    conn: Connection,
    *,
    account_id: UUID,
    kind: str,
    amount: int,
    actor: str,
    reference_type: str | None = None,
    reference_id: UUID | None = None,
    note: str,
    now: datetime,
) -> UUID:
    entry_id = uuid4()
    conn.execute(
        "INSERT INTO credit_entry (id, account_id, kind, amount, actor,"
        " reference_type, reference_id, note, created_at)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (entry_id, account_id, kind, amount, actor, reference_type, reference_id, note, now),
    )
    return entry_id


def grant_credits(
    conn: Connection,
    *,
    account_id: UUID,
    amount: int,
    actor: str,
    reference_type: str | None = None,
    reference_id: UUID | None = None,
    note: str,
    now: datetime,
) -> UUID:
    """A Credit Grant: always raises the balance. No pipeline, no below-zero check."""
    return insert_credit_entry(
        conn,
        account_id=account_id,
        kind=CreditEntryKind.GRANT,
        amount=amount,
        actor=actor,
        reference_type=reference_type,
        reference_id=reference_id,
        note=note,
        now=now,
    )


def insert_adjustment(
    conn: Connection,
    *,
    account_id: UUID,
    amount: int,
    actor: str,
    refusal_message: str,
    reference_type: str | None = None,
    reference_id: UUID | None = None,
    note: str,
    now: datetime,
) -> UUID:
    """An Adjustment: refused, not clamped, if it would take the balance below zero.

    `refusal_message` is the caller-resolved copy for that refusal (from
    `config.setting("credit_ledger", "adjustment_below_zero_message")`) — user-visible
    strings live in defaults.toml, not here, so this function never hardcodes one.

    Race-safe under concurrent Adjustments on the same account: this call must run
    inside the same transaction as the caller's `with pool.connection()` block (every
    store function assumes this — see redeem_magic_link_token's single-use guarantee
    for the same idiom). A transaction-scoped advisory lock keyed on the account
    serialises the read-balance/insert pair with any other Adjustment for that
    account, so two concurrent below-zero checks can never both read the same
    balance and both succeed. The lock is released automatically when the
    transaction commits or rolls back.
    """
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (str(account_id),))
    current_balance = balance_for_account(conn, account_id=account_id)
    if would_go_negative(current_balance=current_balance, amount=amount):
        raise BalanceWouldGoNegative(refusal_message)
    return insert_credit_entry(
        conn,
        account_id=account_id,
        kind=CreditEntryKind.ADJUSTMENT,
        amount=amount,
        actor=actor,
        reference_type=reference_type,
        reference_id=reference_id,
        note=note,
        now=now,
    )
