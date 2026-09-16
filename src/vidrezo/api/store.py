"""Every SQL statement the API issues."""

from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from psycopg import Connection
from psycopg.types.json import Jsonb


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
