"""Every SQL statement the API issues."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from psycopg import Connection
from psycopg import errors as pg_errors
from psycopg.types.json import Jsonb

from vidrezo.config import Config
from vidrezo.domain.credit_ledger import (
    BELOW_ZERO_SQLSTATE,
    BalanceWouldGoNegative,
    CreditEntryKind,
    UnsafeConnectionForLedgerWrite,
    would_go_negative,
)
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
    filename: str | None
    declared_bytes: int | None
    blob_key: str
    upload_id: str | None
    platform: str | None
    source_url: str | None
    duration_seconds: float | None
    receive_failed_reason: str | None


def insert_source_video(
    conn: Connection,
    *,
    source_video_id: UUID,
    account_id: UUID,
    kind: str,
    blob_key: str,
    now: datetime,
    filename: str | None = None,
    declared_bytes: int | None = None,
    upload_id: str | None = None,
    platform: str | None = None,
    source_url: str | None = None,
) -> None:
    """One row, either kind (D2): an upload carries filename/declared_bytes/upload_id and
    no platform/source_url; an import carries platform/source_url and none of the other
    three — migrations/0010's CHECK enforces the pairing, this just supplies whichever
    half the caller has.
    """
    conn.execute(
        "INSERT INTO source_video (id, account_id, kind, filename, declared_bytes,"
        " rights_attested_at, blob_key, upload_id, platform, source_url, created_at)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            source_video_id,
            account_id,
            kind,
            filename,
            declared_bytes,
            now,
            blob_key,
            upload_id,
            platform,
            source_url,
            now,
        ),
    )


def get_source_video(conn: Connection, *, source_video_id: UUID) -> SourceVideoRow | None:
    row = conn.execute(
        "SELECT id, account_id, kind, filename, declared_bytes, blob_key, upload_id,"
        " platform, source_url, duration_seconds, receive_failed_reason"
        " FROM source_video WHERE id = %s",
        (source_video_id,),
    ).fetchone()
    return SourceVideoRow(*row) if row else None


def record_probe_result(
    conn: Connection,
    *,
    source_video_id: UUID,
    duration_seconds: float | None,
    receive_failed_reason: str | None,
) -> None:
    """The one write both an upload's finalize-and-probe and an import's fetch-and-probe
    converge on (D1): duration_seconds on success, receive_failed_reason on either a
    too-long upload or a refused import — duration_seconds stays None for the latter,
    since no probe ever ran.
    """
    conn.execute(
        "UPDATE source_video SET duration_seconds = %s, receive_failed_reason = %s WHERE id = %s",
        (duration_seconds, receive_failed_reason, source_video_id),
    )


# --- Import (KAN-91) ----------------------------------------------------------------


def insert_import_attempt(
    conn: Connection,
    *,
    source_video_id: UUID,
    account_id: UUID,
    platform: str,
    client: str,
    outcome: str,
    bytes_fetched: int,
    now: datetime,
) -> UUID:
    """Append-only by convention (see migrations/0010): the one row per fetch attempt
    that AC7 (queryable per platform) and AC6 (the monthly cap) both read from.
    """
    attempt_id = uuid4()
    conn.execute(
        "INSERT INTO import_attempt (id, source_video_id, account_id, platform, client,"
        " outcome, bytes_fetched, created_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
        (attempt_id, source_video_id, account_id, platform, client, outcome, bytes_fetched, now),
    )
    return attempt_id


@dataclass(frozen=True)
class ImportAttemptRow:
    id: UUID
    source_video_id: UUID
    account_id: UUID
    platform: str
    client: str
    outcome: str
    bytes_fetched: int
    created_at: datetime


def import_attempts_for_platform(conn: Connection, *, platform: str) -> list[ImportAttemptRow]:
    """AC7: every attempt's platform, client and outcome, filterable by platform alone."""
    rows = conn.execute(
        "SELECT id, source_video_id, account_id, platform, client, outcome, bytes_fetched,"
        " created_at FROM import_attempt WHERE platform = %s ORDER BY created_at DESC",
        (platform,),
    ).fetchall()
    return [ImportAttemptRow(*row) for row in rows]


def import_capacity_used_bytes(
    conn: Connection, *, account_id: UUID, since: datetime, until: datetime, max_item_bytes: int
) -> int:
    """The monthly cap's own read (AC6): completed usage this month, plus a worst-case
    reservation (`max_item_bytes`) for every import Job this account has created but not
    yet finished (queued/running).

    Repair cycle 1, blocker 2 (R3): a completed-usage-only SUM left a gap open with *no
    race required* — several imports created back-to-back, none of them drained yet, all
    read the same unchanged completed total and all passed. A job now counts against the
    cap the instant it is created, not once its fetch finishes; it drops out of the
    reservation the moment it reaches a terminal status, at which point its real
    bytes_fetched (if any) is already counted by the completed half instead — "pending"
    and "completed" are mutually exclusive by construction, so nothing is double-counted.
    Call this only inside the advisory-lock scope in api/routes/source_video.py
    (_create_import) — mirrors insert_credit_entry's lock-then-SUM pattern (api/store.py)
    so a concurrent second caller's read reflects the first caller's Job insert instead of
    racing it.
    """
    completed_row = conn.execute(
        "SELECT COALESCE(SUM(bytes_fetched), 0) FROM import_attempt"
        " WHERE account_id = %s AND created_at >= %s AND created_at < %s",
        (account_id, since, until),
    ).fetchone()
    pending_row = conn.execute(
        "SELECT COUNT(*) FROM job"
        " JOIN source_video ON source_video.id = job.reference_id"
        " WHERE job.reference_type = 'source_video' AND job.kind = 'import'"
        "   AND job.status IN ('queued', 'running')"
        "   AND source_video.account_id = %s AND source_video.kind = 'import'",
        (account_id,),
    ).fetchone()
    return completed_row[0] + pending_row[0] * max_item_bytes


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


def _below_zero_message(refusal_message: str | None, config: Config) -> str:
    """The message a below-zero refusal carries: the caller-supplied string if one was
    given, otherwise the config-sourced default (KAN-111) — house rule keeps the string
    in defaults.toml, never in code. Reuses `adjustment_below_zero_message` rather than
    adding a second key: existing callers already pass this same string for Grant
    refusals too (see TestGrant.test_a_grant_is_not_allowed_to_lower_the_balance_below_
    zero), so it is already the one home for "a ledger write was refused for going
    below zero," independent of kind.

    Takes an already-loaded Config rather than calling load_config() itself (KAN-111
    repair, cycle 1): this runs from inside an `except` block on the trigger-backstop
    path, and a fresh load_config() there can itself raise (a missing file, a missing
    key) — that exception would replace BalanceWouldGoNegative with FileNotFoundError
    or KeyError, reintroducing the exact defect this ticket exists to close, just
    moved to a new trigger condition. A dict read on a Config the caller already holds
    cannot do I/O and cannot fail this way.
    """
    if refusal_message is not None:
        return refusal_message
    return config.setting("credit_ledger", "adjustment_below_zero_message")


def insert_credit_entry(
    conn: Connection,
    *,
    account_id: UUID,
    kind: str,
    amount: int,
    actor: str,
    reference_type: str,
    note: str,
    now: datetime,
    config: Config,
    refusal_message: str | None = None,
    reference_id: UUID | None = None,
) -> UUID:
    """The single choke point every ledger write goes through.

    Any entry whose amount is negative is checked against the account's current
    balance before it is written — regardless of kind. The below-zero rule used to
    live only on the Adjustment path, which meant a plain grant_credits(amount=-50)
    call walked straight past it (KAN-88 repair, defect 1): a mislabelled Grant now
    gets exactly the same guard as an Adjustment, because it goes through exactly
    the same code. (A negative amount that would *not* take the balance below zero —
    a small mislabelled Grant against a large balance, say — is not this function's
    concern: the database's kind/sign CHECK constraint refuses it outright,
    independent of the current balance. See migrations/0004_credit_entry_signs.sql.)

    Race-safety (KAN-88 repair, defect 2): a transaction-scoped advisory lock keyed
    on the account serialises the read-balance/insert pair with any other
    negative-amount write for that account, so two concurrent calls can never both
    read the same balance and both succeed. That lock only protects a real
    transaction — a connection in autocommit mode commits each statement on its own,
    so the lock would release before the balance is even read. Rather than document
    that precondition and hope every future caller (KAN-90's admin surface among
    them) respects it, this refuses outright: a negative-amount write on an
    autocommit connection raises UnsafeConnectionForLedgerWrite before touching the
    database at all.

    Defence in depth (KAN-88 repair, decision D-A): the check above is a precondition
    a caller can still be routed around — a raw INSERT issued on this same connection,
    bypassing this function entirely, skips it completely. migrations/0007 adds a
    BEFORE INSERT trigger that recomputes the balance including the new row and RAISEs
    (SQLSTATE BELOW_ZERO_SQLSTATE) if it would go negative, so no INSERT reaches the
    table without passing the same rule, applied from live committed state at write
    time. That trigger is caught here and re-raised as BalanceWouldGoNegative, so a
    caller of this function sees the identical exception and config-sourced message
    on both the normal path and the backstop path — including a caller that never
    supplies refusal_message at all (KAN-111): grant_credits and this function both
    default it to None, so both paths fall back to the same config-sourced default
    (_below_zero_message) rather than leaking a raw psycopg error or a ValueError on
    one path while the other stays clean. The advisory lock above is still required
    alongside the trigger: under READ COMMITTED a BEFORE INSERT trigger's own SUM
    only sees committed rows, so two genuinely concurrent transactions can each pass
    the trigger against the same pre-race balance and both commit — the trigger stops
    bypass and stale reads, the lock stops that race. Neither layer is redundant.
    """
    if amount < 0:
        if conn.autocommit:
            raise UnsafeConnectionForLedgerWrite(
                "a negative-amount ledger write needs a real transaction to check the"
                " balance safely; this connection has autocommit=True"
            )
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (str(account_id),))
        current_balance = balance_for_account(conn, account_id=account_id)
        if would_go_negative(current_balance=current_balance, amount=amount):
            raise BalanceWouldGoNegative(_below_zero_message(refusal_message, config))

    entry_id = uuid4()
    try:
        conn.execute(
            "INSERT INTO credit_entry (id, account_id, kind, amount, actor,"
            " reference_type, reference_id, note, created_at)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (entry_id, account_id, kind, amount, actor, reference_type, reference_id, note, now),
        )
    except pg_errors.DatabaseError as exc:
        if exc.sqlstate == BELOW_ZERO_SQLSTATE:
            raise BalanceWouldGoNegative(_below_zero_message(refusal_message, config)) from exc
        raise
    return entry_id


def grant_credits(
    conn: Connection,
    *,
    account_id: UUID,
    amount: int,
    actor: str,
    reference_type: str,
    note: str,
    now: datetime,
    config: Config,
    refusal_message: str | None = None,
    reference_id: UUID | None = None,
) -> UUID:
    """A Credit Grant. Ordinarily always positive; if `amount` is negative (a
    mislabelled debit), it goes through insert_credit_entry's below-zero guard and
    the database's kind/sign CHECK constraint exactly like any other entry — there
    is no separate, weaker path for Grant.
    """
    return insert_credit_entry(
        conn,
        account_id=account_id,
        kind=CreditEntryKind.GRANT,
        amount=amount,
        actor=actor,
        refusal_message=refusal_message,
        reference_type=reference_type,
        reference_id=reference_id,
        note=note,
        now=now,
        config=config,
    )


def insert_adjustment(
    conn: Connection,
    *,
    account_id: UUID,
    amount: int,
    actor: str,
    refusal_message: str,
    reference_type: str,
    reference_id: UUID | None = None,
    note: str,
    now: datetime,
    config: Config,
) -> UUID:
    """An Adjustment: refused, not clamped, if it would take the balance below zero.

    A thin wrapper — insert_credit_entry is the actual choke point; see its
    docstring for the race-safety and autocommit-refusal guarantees.
    """
    return insert_credit_entry(
        conn,
        account_id=account_id,
        kind=CreditEntryKind.ADJUSTMENT,
        amount=amount,
        actor=actor,
        refusal_message=refusal_message,
        reference_type=reference_type,
        reference_id=reference_id,
        note=note,
        now=now,
        config=config,
    )
