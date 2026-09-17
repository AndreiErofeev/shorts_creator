"""Every SQL statement the API issues."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from psycopg import Connection
from psycopg.types.json import Jsonb

from vidrezo.domain.jobs import JobStatus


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
    idempotency_key: str | None = None,
    now: datetime,
) -> UUID:
    """Insert a queued Job, or hand back the id of the Job an earlier call already made.

    `job`'s `UNIQUE (kind, idempotency_key, attempt)` constraint (migrations/0001) is what
    makes this safe, but only once `attempt` is actually used: a caller that supplies the
    same idempotency_key for the same kind must collide on INSERT while an earlier attempt
    for that key is still queued/running/succeeded (duplicate suppression), but must be able
    to mint a new attempt once the latest one has reached terminal `failed` — otherwise a
    failed import could never be retried (KAN-89 regression). So this first looks up the
    latest attempt for (kind, idempotency_key): non-failed means "return it unchanged";
    failed means "insert attempt + 1". Only then does the INSERT run, still guarded by
    ON CONFLICT DO NOTHING + a fallback SELECT so a second caller racing the same decision
    collides onto the first caller's row instead of minting a duplicate. Callers that pass
    no idempotency_key (e.g. mail Jobs) never take the lookup branch — NULL never conflicts
    with NULL, so every call inserts a fresh attempt-1 row, exactly as before.
    """
    attempt = 1
    if idempotency_key is not None:
        latest = conn.execute(
            "SELECT id, status, attempt FROM job WHERE kind = %s AND idempotency_key = %s"
            " ORDER BY attempt DESC LIMIT 1",
            (kind, idempotency_key),
        ).fetchone()
        if latest is not None:
            latest_id, latest_status, latest_attempt = latest
            if latest_status != JobStatus.FAILED:
                return latest_id
            attempt = latest_attempt + 1

    job_id = uuid4()
    row = conn.execute(
        "INSERT INTO job (id, kind, status, payload, reference_type, reference_id,"
        " idempotency_key, attempt, queued_at)"
        " VALUES (%s, %s, 'queued', %s, %s, %s, %s, %s, %s)"
        " ON CONFLICT (kind, idempotency_key, attempt) DO NOTHING"
        " RETURNING id",
        (
            job_id,
            kind,
            Jsonb(payload),
            reference_type,
            reference_id,
            idempotency_key,
            attempt,
            now,
        ),
    ).fetchone()
    if row is not None:
        return row[0]
    existing = conn.execute(
        "SELECT id FROM job WHERE kind = %s AND idempotency_key = %s AND attempt = %s",
        (kind, idempotency_key, attempt),
    ).fetchone()
    return existing[0]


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


# --- Source Video (KAN-89) -----------------------------------------------------------


@dataclass(frozen=True)
class SourceVideoRow:
    id: UUID
    account_id: UUID
    kind: str
    filename: str
    declared_bytes: int
    blob_key: str
    upload_id: str
    duration_seconds: float | None
    receive_failed_reason: str | None


def insert_source_video(
    conn: Connection,
    *,
    source_video_id: UUID,
    account_id: UUID,
    kind: str,
    filename: str,
    declared_bytes: int,
    blob_key: str,
    upload_id: str,
    now: datetime,
) -> None:
    conn.execute(
        "INSERT INTO source_video (id, account_id, kind, filename, declared_bytes,"
        " rights_attested_at, blob_key, upload_id, created_at)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            source_video_id,
            account_id,
            kind,
            filename,
            declared_bytes,
            now,
            blob_key,
            upload_id,
            now,
        ),
    )


def get_source_video(conn: Connection, *, source_video_id: UUID) -> SourceVideoRow | None:
    row = conn.execute(
        "SELECT id, account_id, kind, filename, declared_bytes, blob_key, upload_id,"
        " duration_seconds, receive_failed_reason FROM source_video WHERE id = %s",
        (source_video_id,),
    ).fetchone()
    return SourceVideoRow(*row) if row else None


def record_probe_result(
    conn: Connection,
    *,
    source_video_id: UUID,
    duration_seconds: float,
    receive_failed_reason: str | None,
) -> None:
    conn.execute(
        "UPDATE source_video SET duration_seconds = %s, receive_failed_reason = %s WHERE id = %s",
        (duration_seconds, receive_failed_reason, source_video_id),
    )


@dataclass(frozen=True)
class LatestJobRow:
    kind: str
    status: str


def latest_job_for(
    conn: Connection, *, reference_type: str, reference_id: UUID
) -> LatestJobRow | None:
    """The most recently queued Job for this reference.

    `seq` (migrations/0005) breaks ties queued_at alone cannot: it is assigned by Postgres
    at insert time and strictly increases with insertion order, so "queued_at DESC, seq DESC"
    always has exactly one answer, even when two Jobs share a queued_at.
    """
    row = conn.execute(
        "SELECT kind, status FROM job WHERE reference_type = %s AND reference_id = %s"
        " ORDER BY queued_at DESC, seq DESC LIMIT 1",
        (reference_type, reference_id),
    ).fetchone()
    return LatestJobRow(kind=row[0], status=row[1]) if row else None
