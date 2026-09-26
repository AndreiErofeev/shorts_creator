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
from vidrezo.domain.analysis import ANALYSIS_REFERENCE_TYPE, AnalysisState
from vidrezo.domain.candidate import CandidateState
from vidrezo.domain.credit_ledger import (
    BELOW_ZERO_SQLSTATE,
    BalanceWouldGoNegative,
    CreditEntryKind,
    UnsafeConnectionForLedgerWrite,
    would_go_negative,
)
from vidrezo.domain.invite_link import (
    InviteLinkAlreadyRedeemed,
    InviteLinkExhaustedOrExpired,
    UnknownInviteLink,
)
from vidrezo.domain.jobs import JobKind, JobStatus
from vidrezo.domain.source_video import LatestImport


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def account_id_for(conn: Connection, email: str) -> UUID | None:
    row = conn.execute(
        "SELECT id FROM account WHERE email = %s AND status = 'active'", (email,)
    ).fetchone()
    return row[0] if row else None


def get_or_create_account(
    conn: Connection,
    *,
    email: str,
    source_video_retention_days: int,
    clip_retention_days: int,
    now: datetime,
) -> tuple[UUID, bool]:
    """The first INSERT INTO account in src/ (KAN-90): invite redemption is the only
    account-creation path this codebase has — sign-in never creates one (auth.py:95).

    Race-safe by construction (KAN-90 repair cycle 1): two different Invite Links
    redeemed concurrently by the same brand-new email both see no active account and
    both used to attempt a raw INSERT — one hit account.email's UNIQUE constraint and
    raised an uncaught UniqueViolation (measured: reproduces 6/6). Catching that
    exception is not enough on its own, because a caught error leaves the transaction
    aborted — every statement after it (grant_credits, insert_session) would fail too,
    short of wrapping the insert in its own SAVEPOINT. `INSERT ... ON CONFLICT (email)
    DO NOTHING RETURNING id` sidesteps the abort entirely (no error is ever raised) and
    reuses a pattern this codebase already trusts for exactly this shape (insert_job's
    ON CONFLICT DO NOTHING + fallback SELECT, above): Postgres blocks this statement on
    the other transaction's uncommitted row (same email, still in flight) and resumes
    once it commits or rolls back; the fallback SELECT then runs its own fresh READ
    COMMITTED snapshot, so it is guaranteed to see the row once the blocking
    transaction has committed.

    The fallback SELECT stays scoped to status = 'active', matching account_id_for,
    rather than picking up whatever row now holds the email: if the conflict is with a
    non-active (e.g. suspended) account instead of a genuine concurrent winner, this
    raises rather than silently granting credit to or signing into that account. No
    code path sets status != 'active' outside tests today, so this branch is
    unreachable in practice — same as before this fix — and deliberately left that way
    (a pre-existing, separately tracked gap, not this repair's job to close).

    Returns `(account_id, created)` (repair cycle 2, Item 5/D16): `created` is True only
    when *this call's own* INSERT is what won the row — the `RETURNING id` firing is
    itself the atomic signal, never a prior `account_id_for` SELECT (check-then-act:
    two concurrent redemptions for the same new email could each read "no account yet"
    and both decide "new," which is fine here but is the exact shape of race a caller
    must not reuse to decide whether mailbox ownership still needs proving). Callers
    apply Retention Policy, initial Feature Flags and the Credit Grant immediately only
    when `created` is True; when False, Item 4/5 requires those to stay pending until
    the redeemer proves they hold the address's mailbox — this function only reports
    which happened, it does not decide what a caller does with that fact.
    """
    account_id = uuid4()
    row = conn.execute(
        "INSERT INTO account (id, email, source_video_retention_days,"
        " clip_retention_days, created_at) VALUES (%s, %s, %s, %s, %s)"
        " ON CONFLICT (email) DO NOTHING RETURNING id",
        (account_id, email, source_video_retention_days, clip_retention_days, now),
    ).fetchone()
    if row is not None:
        return row[0], True

    existing = conn.execute(
        "SELECT id FROM account WHERE email = %s AND status = 'active'", (email,)
    ).fetchone()
    if existing is None:
        raise RuntimeError(
            f"account for {email!r} exists but is not active — cannot redeem an Invite Link into it"
        )
    return existing[0], False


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


class AttemptCapReached(Exception):
    """insert_job would mint an attempt past its `max_attempt` (KAN-112)."""


def insert_job(
    conn: Connection,
    *,
    kind: str,
    payload: dict[str, Any],
    reference_type: str | None = None,
    reference_id: UUID | None = None,
    idempotency_key: str | None = None,
    max_attempt: int | None = None,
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

    `max_attempt` is checked against the attempt computed here, from the same lookup, so a
    caller racing a failure cannot slip past it; exceeding it raises AttemptCapReached.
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
            if max_attempt is not None and attempt > max_attempt:
                raise AttemptCapReached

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


def is_admin(conn: Connection, *, account_id: UUID) -> bool:
    """KAN-122: written only by `vidrezo.ops`, never by an HTTP route."""
    row = conn.execute("SELECT is_admin FROM account WHERE id = %s", (account_id,)).fetchone()
    return bool(row and row[0])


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
    language: str | None
    preview_proxy_key: str | None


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
        " platform, source_url, duration_seconds, receive_failed_reason, language,"
        " preview_proxy_key FROM source_video WHERE id = %s",
        (source_video_id,),
    ).fetchone()
    return SourceVideoRow(*row) if row else None


def update_source_video_language(conn: Connection, *, source_video_id: UUID, language: str) -> None:
    """The creator's correction (PATCH /source-videos/{id}); overwrites whatever ASR found."""
    conn.execute(
        "UPDATE source_video SET language = %s WHERE id = %s", (language, source_video_id)
    )


def record_detected_language(conn: Connection, *, source_video_id: UUID, language: str) -> None:
    """ASR's detection fills the column only while it is empty, so it never overwrites a
    creator's correction made before or during the Analysis (D2)."""
    conn.execute(
        "UPDATE source_video SET language = %s WHERE id = %s AND language IS NULL",
        (language, source_video_id),
    )


def record_preview_proxy(conn: Connection, *, source_video_id: UUID, key: str) -> bool:
    """ADR 0005: set once, by the first Analysis whose encode lands; every later Analysis
    reuses it. False when another got there first -- the one already recorded may be
    range-read right now, so it is never replaced."""
    return (
        conn.execute(
            "UPDATE source_video SET preview_proxy_key = %s"
            " WHERE id = %s AND preview_proxy_key IS NULL",
            (key, source_video_id),
        ).rowcount
        == 1
    )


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


def latest_import_for(conn: Connection, *, source_video_id: UUID) -> LatestImport | None:
    """Status and attempt of this Source Video's latest import Job (KAN-112's cap)."""
    row = conn.execute(
        "SELECT status, attempt FROM job WHERE kind = %s AND idempotency_key = %s"
        " ORDER BY attempt DESC LIMIT 1",
        (JobKind.IMPORT, str(source_video_id)),
    ).fetchone()
    return LatestImport(status=row[0], attempt=row[1]) if row else None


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


# --- Invite Links (KAN-90) ---------------------------------------------------
# invite_link is the onboarding profile a founder hands to a tester; invite_redemption
# is the append-by-construction (no UPDATE/DELETE path exists) record of who has already
# claimed one, keyed on an identity that outlives the account row it once matched (D10).


@dataclass(frozen=True)
class InviteLinkRow:
    id: UUID
    credit_grant_amount: int
    source_video_retention_days: int
    clip_retention_days: int
    feature_flags: list[str]


def create_invite_link(
    conn: Connection,
    *,
    config: Config,
    credit_grant_amount: int | None = None,
    source_video_retention_days: int,
    clip_retention_days: int,
    feature_flags: list[str],
    max_uses: int,
    expires_at: datetime,
    now: datetime,
) -> UUID:
    """Store-level only (D11 — no admin HTTP route in KAN-90; that is KAN-109).

    Omitting `credit_grant_amount` takes `credit_ledger.default_grant_amount`, the
    amount KAN-92 AC7 sizes to cover a source video of the maximum supported duration.
    That default lives in config rather than as a literal here, and an invariant test
    (`tests/test_analysis.py`) fails if the source-duration ceiling is ever raised past
    what it covers — so raising the ceiling cannot silently start under-granting.

    Refuses a non-positive Credit Grant amount here, before it can ever reach the
    ledger (D12): a Grant refusal's message is server-only and worded for an
    Adjustment (`server.credit_ledger.adjustment_below_zero_message`), and KAN-90 is
    the first ticket where a Grant's refusal could otherwise reach an HTTP response
    body at all. Refusing an unusable amount at creation makes that path unreachable
    from an Invite Link. The same rule is also a database CHECK (migrations/0011) as
    defence in depth, matching credit_entry's own kind/sign CHECK.
    """
    if credit_grant_amount is None:
        credit_grant_amount = config.setting("credit_ledger", "default_grant_amount")
    if credit_grant_amount <= 0:
        raise ValueError("an Invite Link's Credit Grant amount must be positive")
    if max_uses <= 0:
        raise ValueError("an Invite Link's max_uses must be positive")

    link_id = uuid4()
    conn.execute(
        "INSERT INTO invite_link (id, credit_grant_amount, source_video_retention_days,"
        " clip_retention_days, feature_flags, max_uses, expires_at, created_at)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
        (
            link_id,
            credit_grant_amount,
            source_video_retention_days,
            clip_retention_days,
            feature_flags,
            max_uses,
            expires_at,
            now,
        ),
    )
    return link_id


def redeem_invite_link(
    conn: Connection, *, invite_link_id: UUID, identity_key: str, now: datetime
) -> InviteLinkRow:
    """Claim one redemption of an Invite Link, or raise the reason it cannot be claimed.

    Order matters, on purpose: the identity claim (AC3/AC5, via the UNIQUE(invite_link_
    id, identity_key) index) happens *before* the max-uses claim (AC4). A repeat attempt
    by an identity that already redeemed must not consume a use — otherwise one identity
    retrying could exhaust max_uses and starve every other tester, which is worse than
    anything the ACs ask for. Both claims run on `conn`'s open transaction; the caller
    must not commit until this returns, so a failure on either claim rolls both back
    together (raising out of the `with pool.connection()` block does this automatically,
    the same mechanics auth.py's redeem_magic_link relies on).

    A caught pg_errors.UniqueViolation or ForeignKeyViolation leaves this transaction
    aborted — safe here because the caller's next move on either path is to let the
    exception propagate and close the connection, never to keep using it.
    """
    try:
        conn.execute(
            "INSERT INTO invite_redemption (id, invite_link_id, identity_key, created_at)"
            " VALUES (%s, %s, %s, %s)",
            (uuid4(), invite_link_id, identity_key, now),
        )
    except pg_errors.UniqueViolation as exc:
        raise InviteLinkAlreadyRedeemed from exc
    except pg_errors.ForeignKeyViolation as exc:
        raise UnknownInviteLink from exc

    row = conn.execute(
        "UPDATE invite_link SET redemption_count = redemption_count + 1"
        " WHERE id = %s AND redemption_count < max_uses AND expires_at > %s"
        " RETURNING id, credit_grant_amount, source_video_retention_days,"
        " clip_retention_days, feature_flags",
        (invite_link_id, now),
    ).fetchone()
    if row is None:
        raise InviteLinkExhaustedOrExpired
    return InviteLinkRow(*row)


def mark_redemption_applied(
    conn: Connection, *, invite_link_id: UUID, identity_key: str, now: datetime
) -> None:
    """Item 4/5 (repair cycle 2), the brand-new-account path: grant/retention/flags are
    applied in this same request, so the redemption this transaction just inserted via
    redeem_invite_link (D15 — that function is unchanged) must not be left pending for a
    later magic-link click to (re-)apply — an unrelated future sign-in would otherwise
    re-grant it. `WHERE applied_at IS NULL` makes a stray second call a no-op rather than
    a silent double-mark, though nothing on this path can race it: the row is still only
    visible inside this uncommitted transaction.
    """
    conn.execute(
        "UPDATE invite_redemption SET applied_at = %s"
        " WHERE invite_link_id = %s AND identity_key = %s AND applied_at IS NULL",
        (now, invite_link_id, identity_key),
    )


@dataclass(frozen=True)
class PendingRedemptionRow:
    id: UUID
    invite_link_id: UUID
    credit_grant_amount: int
    source_video_retention_days: int
    clip_retention_days: int
    feature_flags: list[str]


def claim_pending_redemptions(
    conn: Connection, *, identity_key: str, now: datetime
) -> list[PendingRedemptionRow]:
    """Item 5, seam A (repair cycle 2): atomically claim every still-pending redemption
    for this identity key and return each one's Invite Link profile, oldest first, so a
    caller can apply D13's last-write-wins in the order the redemptions actually happened.

    The claim *is* the UPDATE — `WHERE applied_at IS NULL` — never a prior SELECT: this
    is the money path, and two concurrent completions (two valid magic-link tokens for
    the same address, redeemed at the same instant) must not both grant the same
    redemption. Postgres serialises them on this single statement's row locks, so only
    the transaction that commits first ever sees these rows as unclaimed; the second
    always gets back an empty list for anything the first already took. The `UPDATE ...
    FROM invite_link` join reads each profile off the very row this call claimed, so a
    caller can never grant off a row it did not itself claim.
    """
    rows = conn.execute(
        "UPDATE invite_redemption r SET applied_at = %s"
        " FROM invite_link l"
        " WHERE r.identity_key = %s AND r.applied_at IS NULL AND l.id = r.invite_link_id"
        " RETURNING r.id, r.invite_link_id, r.created_at, l.credit_grant_amount,"
        " l.source_video_retention_days, l.clip_retention_days, l.feature_flags",
        (now, identity_key),
    ).fetchall()
    rows.sort(key=lambda row: row[2])  # created_at ascending — D13's application order
    return [
        PendingRedemptionRow(
            id=row[0],
            invite_link_id=row[1],
            credit_grant_amount=row[3],
            source_video_retention_days=row[4],
            clip_retention_days=row[5],
            feature_flags=row[6],
        )
        for row in rows
    ]


def apply_retention(
    conn: Connection,
    *,
    account_id: UUID,
    source_video_retention_days: int,
    clip_retention_days: int,
) -> None:
    """D13: a second, different Invite Link's Retention Policy is last-write-wins — one
    assignment, not a precedence engine. An UPDATE already has that property for free.
    """
    conn.execute(
        "UPDATE account SET source_video_retention_days = %s, clip_retention_days = %s"
        " WHERE id = %s",
        (source_video_retention_days, clip_retention_days, account_id),
    )


def replace_feature_flags(
    conn: Connection, *, account_id: UUID, names: list[str], now: datetime
) -> None:
    """D13: the newest redemption's flag set replaces the account's whole set, rather
    than merging — "one assignment, not a precedence engine," the same rule applied to
    Retention Policy above.
    """
    conn.execute("DELETE FROM feature_flag WHERE account_id = %s", (account_id,))
    for name in names:
        conn.execute(
            "INSERT INTO feature_flag (account_id, name, created_at) VALUES (%s, %s, %s)",
            (account_id, name, now),
        )


def feature_flags_for_account(conn: Connection, *, account_id: UUID) -> list[str]:
    rows = conn.execute(
        "SELECT name FROM feature_flag WHERE account_id = %s ORDER BY name", (account_id,)
    ).fetchall()
    return [row[0] for row in rows]


# --- Analysis (KAN-92) --------------------------------------------------------------
# D1: a minimal row (id, account_id, source_video_id, window, preset, candidate_count,
# state, created_at) — the Charge's reference_id points here, not at the enqueued Job.
# model/prompt_version/critic_enabled (spec-mvp.md's eventual shape) are KAN-94's own
# addition (0015_candidate.sql) — nullable, since confirm-time still does not know them;
# the Analysis Job's segmentation phase fills them in once it actually runs.


@dataclass(frozen=True)
class AnalysisRow:
    id: UUID
    account_id: UUID
    source_video_id: UUID
    preset: str
    clip_lo_seconds: int
    clip_hi_seconds: int
    candidate_count: int
    state: str
    created_at: datetime
    model: str | None
    prompt_version: str | None
    critic_enabled: bool | None
    failure_reason: str | None
    retry_of: UUID | None


def insert_analysis(
    conn: Connection,
    *,
    analysis_id: UUID,
    account_id: UUID,
    source_video_id: UUID,
    preset: str,
    clip_lo_seconds: int,
    clip_hi_seconds: int,
    candidate_count: int,
    state: str,
    now: datetime,
    retry_of: UUID | None = None,
) -> None:
    conn.execute(
        "INSERT INTO analysis (id, account_id, source_video_id, preset, clip_lo_seconds,"
        " clip_hi_seconds, candidate_count, state, created_at, retry_of)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            analysis_id,
            account_id,
            source_video_id,
            preset,
            clip_lo_seconds,
            clip_hi_seconds,
            candidate_count,
            state,
            now,
            retry_of,
        ),
    )


def get_analysis(conn: Connection, *, analysis_id: UUID) -> AnalysisRow | None:
    row = conn.execute(
        "SELECT id, account_id, source_video_id, preset, clip_lo_seconds, clip_hi_seconds,"
        " candidate_count, state, created_at, model, prompt_version, critic_enabled,"
        " failure_reason, retry_of"
        " FROM analysis WHERE id = %s",
        (analysis_id,),
    ).fetchone()
    return AnalysisRow(*row) if row else None


def retry_for(conn: Connection, *, analysis_id: UUID) -> UUID | None:
    """The Analysis that already retries this one, if any (one per failure, 0016)."""
    row = conn.execute("SELECT id FROM analysis WHERE retry_of = %s", (analysis_id,)).fetchone()
    return row[0] if row else None


def analysis_outcomes_through(
    conn: Connection, *, source_video_id: UUID, created_at: datetime
) -> list[tuple[str, str | None]]:
    """(state, failure_reason) of this Source Video's Analyses up to `created_at`, newest
    first -- the input to domain.analysis.zero_candidate_streak."""
    return conn.execute(
        "SELECT state, failure_reason FROM analysis"
        " WHERE source_video_id = %s AND created_at <= %s ORDER BY created_at DESC",
        (source_video_id, created_at),
    ).fetchall()


def copy_transcript_chunks(
    conn: Connection, *, from_analysis_id: UUID, to_analysis_id: UUID
) -> int:
    """ADR 0001: a retry skips the transcription its failed predecessor already paid for.
    Chunks keep the paying attempt's job_id and cost; the retry's own Job spends nothing
    on them."""
    return conn.execute(
        "INSERT INTO transcript (analysis_id, chunk_index, start_seconds, end_seconds,"
        " language, words, vendor_cost_microcents, cost_source, job_id, created_at, expires_at)"
        " SELECT %s, chunk_index, start_seconds, end_seconds, language, words,"
        " vendor_cost_microcents, cost_source, job_id, created_at, expires_at"
        " FROM transcript WHERE analysis_id = %s ON CONFLICT DO NOTHING",
        (to_analysis_id, from_analysis_id),
    ).rowcount


def lock_analysis_if_confirmed(conn: Connection, *, analysis_id: UUID) -> bool:
    """Row-locks the Analysis for the rest of the transaction; False once it has left
    `confirmed` -- another observer already settled it, so nothing may be persisted."""
    row = conn.execute(
        "SELECT state FROM analysis WHERE id = %s FOR UPDATE", (analysis_id,)
    ).fetchone()
    return row is not None and row[0] == AnalysisState.CONFIRMED


def record_segmentation_params(
    conn: Connection,
    *,
    analysis_id: UUID,
    model: str,
    prompt_version: str,
    critic_enabled: bool,
) -> None:
    """Written once, when the Analysis Job's segmentation phase actually runs (never at
    confirm time) -- so it is set even on a zero-Candidate outcome, which is how the
    Candidates route can say "0 of N" rather than leave the creator wondering whether
    Segmentation ran at all."""
    conn.execute(
        "UPDATE analysis SET model = %s, prompt_version = %s, critic_enabled = %s WHERE id = %s",
        (model, prompt_version, critic_enabled, analysis_id),
    )


@dataclass(frozen=True)
class JobIdempotencyRow:
    id: UUID
    status: str
    reference_id: UUID | None


def job_by_idempotency_key(
    conn: Connection, *, kind: str, idempotency_key: str
) -> JobIdempotencyRow | None:
    """The same (kind, idempotency_key) lookup insert_job does internally, exposed so a
    caller can decide *before* writing anything else (an Analysis row, a Charge) whether
    this confirmation is a duplicate of one already queued/running/succeeded (D5) — an
    attempt in the terminal `failed` state does not count as a live duplicate, mirroring
    insert_job's own attempt-lookup rule.
    """
    row = conn.execute(
        "SELECT id, status, reference_id FROM job WHERE kind = %s AND idempotency_key = %s"
        " ORDER BY attempt DESC LIMIT 1",
        (kind, idempotency_key),
    ).fetchone()
    return JobIdempotencyRow(*row) if row else None


# --- Transcription (KAN-93) -------------------------------------------------


def latest_analysis_job_for_source_video(
    conn: Connection, *, source_video_id: UUID
) -> LatestJobRow | None:
    """The most recently queued Analysis Job across every Analysis of this Source Video —
    `latest_job_for` sees only the Import Job (reference_type="source_video")."""
    row = conn.execute(
        "SELECT job.kind, job.status FROM job JOIN analysis ON analysis.id = job.reference_id"
        " WHERE job.reference_type = 'analysis' AND job.kind = %s"
        " AND analysis.source_video_id = %s"
        " ORDER BY job.queued_at DESC, job.seq DESC LIMIT 1",
        (JobKind.ANALYSIS, source_video_id),
    ).fetchone()
    return LatestJobRow(kind=row[0], status=row[1]) if row else None


@dataclass(frozen=True)
class TranscriptChunkRow:
    chunk_index: int
    start_seconds: float
    end_seconds: float
    language: str
    words: list[dict[str, Any]]  # [{text, start, end}], absolute seconds
    vendor_cost_microcents: int
    cost_source: str
    job_id: UUID
    created_at: datetime
    expires_at: datetime


def transcript_chunks(conn: Connection, *, analysis_id: UUID) -> list[TranscriptChunkRow]:
    rows = conn.execute(
        "SELECT chunk_index, start_seconds, end_seconds, language, words,"
        " vendor_cost_microcents, cost_source, job_id, created_at, expires_at"
        " FROM transcript WHERE analysis_id = %s ORDER BY chunk_index",
        (analysis_id,),
    ).fetchall()
    return [TranscriptChunkRow(*row) for row in rows]


def transcript_chunk_windows(
    conn: Connection, *, analysis_id: UUID
) -> dict[int, tuple[float, float]]:
    """chunk_index -> (start, end) of what is already paid for, without the words."""
    rows = conn.execute(
        "SELECT chunk_index, start_seconds, end_seconds FROM transcript WHERE analysis_id = %s",
        (analysis_id,),
    ).fetchall()
    return {index: (start, end) for index, start, end in rows}


def delete_transcript_chunks(conn: Connection, *, analysis_id: UUID) -> None:
    conn.execute("DELETE FROM transcript WHERE analysis_id = %s", (analysis_id,))


def insert_transcript_chunk(
    conn: Connection,
    *,
    analysis_id: UUID,
    chunk_index: int,
    start_seconds: float,
    end_seconds: float,
    language: str,
    words: list[dict[str, Any]],
    vendor_cost_microcents: int,
    cost_source: str,
    job_id: UUID,
    now: datetime,
    expires_at: datetime,
) -> None:
    conn.execute(
        "INSERT INTO transcript (analysis_id, chunk_index, start_seconds, end_seconds,"
        " language, words, vendor_cost_microcents, cost_source, job_id, created_at, expires_at)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            analysis_id,
            chunk_index,
            start_seconds,
            end_seconds,
            language,
            Jsonb(words),
            vendor_cost_microcents,
            cost_source,
            job_id,
            now,
            expires_at,
        ),
    )


def add_job_vendor_cost(conn: Connection, *, job_id: UUID, microcents: int) -> None:
    conn.execute(
        "UPDATE job SET vendor_cost_microcents = vendor_cost_microcents + %s WHERE id = %s",
        (microcents, job_id),
    )


# --- Candidates (KAN-94) ------------------------------------------------------------
# D2: start_seconds/end_seconds are the raw quote-to-word-timestamp match, with no guard
# chain applied yet (KAN-95 owns the 0.15s pad, duration clamp, dedupe, pause/scene-change
# snap on top of these). `rank` is the global cross-chunk order Segmentation produced —
# persisted rather than re-derived from score at read time, since AC2 forbids the score
# itself from ever answering that question again.


@dataclass(frozen=True)
class CandidateRow:
    id: UUID
    analysis_id: UUID
    chunk_index: int
    rank: int
    start_line_idx: int
    end_line_idx: int
    title: str
    reason: str
    score: int
    start_quote: str
    end_quote: str
    start_seconds: float
    end_seconds: float
    match_start_ratio: float
    match_end_ratio: float
    snap: str
    state: str
    model: str
    prompt_version: str
    critic_verdict: dict[str, Any] | None
    guard_moves: list[dict[str, Any]]
    created_at: datetime


def insert_candidate(
    conn: Connection,
    *,
    candidate_id: UUID,
    analysis_id: UUID,
    chunk_index: int,
    rank: int,
    start_line_idx: int,
    end_line_idx: int,
    title: str,
    reason: str,
    score: int,
    start_quote: str,
    end_quote: str,
    start_seconds: float,
    end_seconds: float,
    match_start_ratio: float,
    match_end_ratio: float,
    snap: str,
    model: str,
    prompt_version: str,
    critic_verdict: dict[str, Any] | None,
    guard_moves: list[dict[str, Any]],
    job_id: UUID,
    now: datetime,
) -> None:
    conn.execute(
        "INSERT INTO candidate (id, analysis_id, chunk_index, rank, start_line_idx,"
        " end_line_idx, title, reason, score, start_quote, end_quote, start_seconds,"
        " end_seconds, match_start_ratio, match_end_ratio, snap, state, model,"
        " prompt_version, critic_verdict, guard_moves, job_id, created_at)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,"
        " %s, %s, %s, %s, %s, %s)",
        (
            candidate_id,
            analysis_id,
            chunk_index,
            rank,
            start_line_idx,
            end_line_idx,
            title,
            reason,
            score,
            start_quote,
            end_quote,
            start_seconds,
            end_seconds,
            match_start_ratio,
            match_end_ratio,
            snap,
            CandidateState.PROPOSED,
            model,
            prompt_version,
            Jsonb(critic_verdict) if critic_verdict is not None else None,
            Jsonb(guard_moves),
            job_id,
            now,
        ),
    )


def candidates_for_analysis(conn: Connection, *, analysis_id: UUID) -> list[CandidateRow]:
    rows = conn.execute(
        "SELECT id, analysis_id, chunk_index, rank, start_line_idx, end_line_idx, title,"
        " reason, score, start_quote, end_quote, start_seconds, end_seconds,"
        " match_start_ratio, match_end_ratio, snap, state, model, prompt_version,"
        " critic_verdict, guard_moves, created_at"
        " FROM candidate WHERE analysis_id = %s ORDER BY rank",
        (analysis_id,),
    ).fetchall()
    return [CandidateRow(*row) for row in rows]


def get_candidate(conn: Connection, *, candidate_id: UUID) -> CandidateRow | None:
    row = conn.execute(
        "SELECT id, analysis_id, chunk_index, rank, start_line_idx, end_line_idx, title,"
        " reason, score, start_quote, end_quote, start_seconds, end_seconds,"
        " match_start_ratio, match_end_ratio, snap, state, model, prompt_version,"
        " critic_verdict, guard_moves, created_at"
        " FROM candidate WHERE id = %s",
        (candidate_id,),
    ).fetchone()
    return CandidateRow(*row) if row else None


def update_candidate_state(conn: Connection, *, candidate_id: UUID, state: str) -> None:
    conn.execute("UPDATE candidate SET state = %s WHERE id = %s", (state, candidate_id))


# --- Segmentation Re-run (KAN-105) --------------------------------------------------


class RerunAllowanceSpent(Exception):
    pass


class RerunNotAvailable(Exception):
    """The Analysis has not succeeded (still running, or failed and refunded)."""


def insert_segmentation_rerun(
    conn: Connection,
    *,
    analysis_id: UUID,
    payload: dict[str, Any],
    max_reruns: int,
    now: datetime,
) -> tuple[UUID, bool]:
    """Queue a Re-run of a succeeded Analysis, or hand back the one already queued or
    running (created=False). The bound counts every Re-run that has not failed -- a
    failed one gives its place back -- and is checked under the Analysis row lock, so
    concurrent requests serialise here and none slips past it. Returns (job_id, created)."""
    row = conn.execute(
        "SELECT state FROM analysis WHERE id = %s FOR UPDATE", (analysis_id,)
    ).fetchone()
    if row is None or row[0] != AnalysisState.SUCCEEDED:
        raise RerunNotAvailable
    in_flight = conn.execute(
        "SELECT id FROM job WHERE kind = %s AND reference_id = %s AND status IN (%s, %s)"
        " ORDER BY seq DESC LIMIT 1",
        (JobKind.SEGMENTATION_RERUN, analysis_id, JobStatus.QUEUED, JobStatus.RUNNING),
    ).fetchone()
    if in_flight is not None:
        return in_flight[0], False
    if rerun_allowance_used(conn, analysis_id=analysis_id) >= max_reruns:
        raise RerunAllowanceSpent
    job_id = insert_job(
        conn,
        kind=JobKind.SEGMENTATION_RERUN,
        payload=payload,
        reference_type=ANALYSIS_REFERENCE_TYPE,
        reference_id=analysis_id,
        idempotency_key=uuid4().hex,
        now=now,
    )
    return job_id, True


def rerun_allowance_used(conn: Connection, *, analysis_id: UUID) -> int:
    return conn.execute(
        "SELECT count(*) FROM job WHERE kind = %s AND reference_id = %s AND status <> %s",
        (JobKind.SEGMENTATION_RERUN, analysis_id, JobStatus.FAILED),
    ).fetchone()[0]


@dataclass(frozen=True)
class RerunJobRow:
    status: str
    payload: dict[str, Any]


def rerun_jobs(conn: Connection, *, analysis_id: UUID) -> list[RerunJobRow]:
    """This Analysis's Re-run attempts, newest first."""
    rows = conn.execute(
        "SELECT status, payload FROM job WHERE kind = %s AND reference_id = %s"
        " ORDER BY queued_at DESC, seq DESC",
        (JobKind.SEGMENTATION_RERUN, analysis_id),
    ).fetchall()
    return [RerunJobRow(*row) for row in rows]


def decided_candidate_spans(conn: Connection, *, analysis_id: UUID) -> list[tuple[float, float]]:
    rows = conn.execute(
        "SELECT start_seconds, end_seconds FROM candidate WHERE analysis_id = %s AND state <> %s",
        (analysis_id, CandidateState.PROPOSED),
    ).fetchall()
    return [(start, end) for start, end in rows]


def lock_analysis_row(conn: Connection, *, analysis_id: UUID) -> None:
    conn.execute("SELECT 1 FROM analysis WHERE id = %s FOR UPDATE", (analysis_id,))


def delete_proposed_candidates(conn: Connection, *, analysis_id: UUID) -> None:
    """Only undecided Candidates. A Clip is rendered from a kept one (KAN-100), so it
    is never reached from here."""
    conn.execute(
        "DELETE FROM candidate WHERE analysis_id = %s AND state = %s",
        (analysis_id, CandidateState.PROPOSED),
    )


def max_candidate_rank(conn: Connection, *, analysis_id: UUID) -> int:
    return conn.execute(
        "SELECT COALESCE(max(rank), 0) FROM candidate WHERE analysis_id = %s", (analysis_id,)
    ).fetchone()[0]


# --- Admin (KAN-99) -----------------------------------------------------------------

# A Job is every attempt sharing (kind, idempotency_key); an unkeyed row is its own Job.
_JOB_KEY = "COALESCE(job.idempotency_key, job.id::text)"
_JOB_SOURCE_VIDEO = (
    "LEFT JOIN source_video ON source_video.id = (job.payload->>'source_video_id')::uuid"
)


@dataclass(frozen=True)
class AdminJobAttemptRow:
    id: UUID
    kind: str
    status: str
    attempt: int
    queued_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    error: str | None
    vendor_cost_microcents: int
    source_video_id: UUID | None
    account_email: str | None
    is_latest_attempt: bool
    analysis_id: UUID | None
    analysis_state: str | None
    analysis_refunded: bool


def admin_job_attempts(conn: Connection, *, limit: int) -> list[AdminJobAttemptRow]:
    """One row per attempt, newest first, with what the panel needs to offer Retry/Refund."""
    rows = conn.execute(
        "SELECT job.id, job.kind, job.status, job.attempt, job.queued_at, job.started_at,"
        " job.finished_at, job.error, job.vendor_cost_microcents, source_video.id,"
        " account.email,"
        " NOT EXISTS (SELECT 1 FROM job later WHERE later.kind = job.kind"
        "   AND later.idempotency_key = job.idempotency_key AND later.attempt > job.attempt),"
        " analysis.id, analysis.state,"
        " EXISTS (SELECT 1 FROM credit_entry WHERE credit_entry.kind = %s"
        "   AND credit_entry.reference_type = 'analysis'"
        "   AND credit_entry.reference_id = analysis.id)"
        f" FROM job {_JOB_SOURCE_VIDEO}"
        " LEFT JOIN account ON account.id = source_video.account_id"
        " LEFT JOIN analysis ON job.reference_type = 'analysis' AND analysis.id = job.reference_id"
        " ORDER BY job.queued_at DESC, job.seq DESC LIMIT %s",
        (CreditEntryKind.REFUND, limit),
    ).fetchall()
    return [AdminJobAttemptRow(*row) for row in rows]


@dataclass(frozen=True)
class JobCostRow:
    kind: str
    job_key: str
    attempts: int
    vendor_cost_microcents: int
    source_video_id: UUID | None
    source_seconds: float | None
    last_queued_at: datetime


def job_costs(conn: Connection) -> list[JobCostRow]:
    """Every Job's cost summed over its attempts, newest first."""
    rows = conn.execute(
        f"SELECT job.kind, {_JOB_KEY}, count(*),"
        " COALESCE(sum(job.vendor_cost_microcents), 0)::bigint,"
        " source_video.id, source_video.duration_seconds, max(job.queued_at)"
        f" FROM job {_JOB_SOURCE_VIDEO}"
        f" GROUP BY job.kind, {_JOB_KEY}, source_video.id, source_video.duration_seconds"
        " ORDER BY max(job.queued_at) DESC, max(job.seq) DESC",
    ).fetchall()
    return [JobCostRow(*row) for row in rows]


@dataclass(frozen=True)
class JobRow:
    id: UUID
    kind: str
    status: str
    attempt: int
    idempotency_key: str | None
    reference_type: str | None
    reference_id: UUID | None
    payload: dict[str, Any]


def get_job(conn: Connection, *, job_id: UUID) -> JobRow | None:
    row = conn.execute(
        "SELECT id, kind, status, attempt, idempotency_key, reference_type, reference_id, payload"
        " FROM job WHERE id = %s",
        (job_id,),
    ).fetchone()
    return JobRow(*row) if row else None


def latest_attempt_of(conn: Connection, *, job: JobRow) -> JobRow:
    if job.idempotency_key is None:
        return job
    row = conn.execute(
        "SELECT id, kind, status, attempt, idempotency_key, reference_type, reference_id, payload"
        " FROM job WHERE kind = %s AND idempotency_key = %s ORDER BY attempt DESC LIMIT 1",
        (job.kind, job.idempotency_key),
    ).fetchone()
    return JobRow(*row)


def refund_analysis_in_full(
    conn: Connection, *, analysis_id: UUID, actor: str, note: str, now: datetime
) -> bool:
    """The admin's Refund: the whole Charge reversed, never an amount the caller picks.
    Once per Analysis is `credit_entry_one_refund_per_reference`'s call (0016), not an
    `if` -- a second press, concurrent or not, lands on DO NOTHING. True if written."""
    row = conn.execute(
        "INSERT INTO credit_entry (id, account_id, kind, amount, actor, reference_type,"
        " reference_id, note, created_at)"
        " SELECT %s, account_id, %s, -amount, %s, reference_type, reference_id, %s, %s"
        " FROM credit_entry WHERE kind = %s AND reference_type = 'analysis' AND reference_id = %s"
        " ON CONFLICT (reference_type, reference_id)"
        " WHERE kind = 'refund' AND reference_id IS NOT NULL DO NOTHING RETURNING id",
        (uuid4(), CreditEntryKind.REFUND, actor, note, now, CreditEntryKind.CHARGE, analysis_id),
    ).fetchone()
    return row is not None


def analysed_source_seconds(conn: Connection) -> float:
    """Source seconds per Analysis a creator started, retries excluded: a retry reuses its
    predecessor's transcript, so its hours were already counted."""
    return conn.execute(
        "SELECT COALESCE(sum(source_video.duration_seconds), 0)::float8 FROM analysis"
        " JOIN source_video ON source_video.id = analysis.source_video_id"
        " WHERE analysis.retry_of IS NULL",
    ).fetchone()[0]


def analysis_charge_amount(conn: Connection, *, analysis_id: UUID) -> int:
    row = conn.execute(
        "SELECT -amount FROM credit_entry"
        " WHERE kind = %s AND reference_type = 'analysis' AND reference_id = %s",
        (CreditEntryKind.CHARGE, analysis_id),
    ).fetchone()
    return row[0] if row else 0
