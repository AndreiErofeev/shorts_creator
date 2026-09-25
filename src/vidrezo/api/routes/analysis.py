from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field

from vidrezo.api import store
from vidrezo.api.deps import get_config, get_current_account, get_pool, get_ports
from vidrezo.api.routes.source_video import _get_owned_source_video
from vidrezo.config import Config
from vidrezo.domain.analysis import (
    ANALYSIS_REFERENCE_TYPE,
    AnalysisState,
    InsufficientBalance,
    clamp_seconds,
    idempotency_key_for,
    offerable_candidate_counts,
    quote_credits,
)
from vidrezo.domain.candidate import tier_for
from vidrezo.domain.credit_ledger import BalanceWouldGoNegative, CreditEntryKind
from vidrezo.domain.jobs import JobKind, JobStatus
from vidrezo.ports import Ports

router = APIRouter(prefix="/source-videos/{source_video_id}/analysis")


class _PresetWindowRequest(BaseModel):
    preset: str
    lo_seconds: int = Field(gt=0)
    hi_seconds: int = Field(gt=0)


class QuoteRequest(_PresetWindowRequest):
    pass


class ConfirmRequest(_PresetWindowRequest):
    candidate_count: int = Field(gt=0)


def _require_known_preset(preset: str, *, config: Config) -> None:
    if preset not in config.public["analysis"]["presets"]:
        raise HTTPException(
            status_code=422, detail=config.public["copy"]["analysis"]["invalid_request"]
        )


def _require_ready(duration_seconds: float | None, *, config: Config) -> float:
    if duration_seconds is None:
        raise HTTPException(status_code=422, detail=config.public["copy"]["analysis"]["not_ready"])
    return duration_seconds


def _clamped_window(request: _PresetWindowRequest, *, config: Config) -> tuple[int, int]:
    absolute_lo = config.setting("analysis", "absolute_lo_seconds")
    absolute_hi = config.setting("analysis", "absolute_hi_seconds")
    lo = clamp_seconds(request.lo_seconds, absolute_lo=absolute_lo, absolute_hi=absolute_hi)
    hi = clamp_seconds(request.hi_seconds, absolute_lo=absolute_lo, absolute_hi=absolute_hi)
    if lo > hi:
        # AC2 clamps, it does not reclamp order back into shape — a window inverted
        # even after both ends are pulled into [15, 300] is a malformed request, not
        # something a clamp can honestly repair.
        raise HTTPException(
            status_code=422, detail=config.public["copy"]["analysis"]["invalid_request"]
        )
    return lo, hi


def _offer_table(
    *, source_seconds: float, preset: str, config: Config
) -> tuple[list[int], str | None]:
    typical_clip_seconds = config.setting("analysis", "presets", preset, "typical_clip_seconds")
    options = config.public["analysis"]["candidate_count_options"]
    offered = offerable_candidate_counts(
        source_seconds=source_seconds, typical_clip_seconds=typical_clip_seconds, options=options
    )
    note = config.public["copy"]["analysis"]["too_short_for_any_count"] if not offered else None
    return offered, note


def _insufficient_balance(*, balance: int, credits_required: int, config: Config) -> HTTPException:
    """AC6's refusal, built in one place so the two exception classes that can reach it
    cannot drift into two different response shapes."""
    copy = config.public["copy"]["analysis"]
    shortfall = credits_required - balance
    return HTTPException(
        status_code=422,
        detail={
            "error": "insufficient_balance",
            "message": copy["insufficient_balance"].format(
                credits_required=credits_required, balance=balance, shortfall=shortfall
            ),
            "balance": balance,
            "credits_required": credits_required,
            "shortfall": shortfall,
            "request_credits_cta": copy["request_credits_cta"],
        },
    )


@router.post("/quote")
def quote_analysis(
    source_video_id: UUID,
    request: QuoteRequest,
    pool: ConnectionPool = Depends(get_pool),
    config: Config = Depends(get_config),
    account: tuple[UUID, str] = Depends(get_current_account),
) -> dict[str, Any]:
    """AC1/AC3: read-only, writes nothing, ever — browsing and configuring cost
    nothing. Credits are ceil(source minutes); the offer table is the subset of
    config's candidate-count options this preset's typical clip length can fill.
    """
    account_id, _email = account
    _require_known_preset(request.preset, config=config)

    with pool.connection() as conn:
        row = _get_owned_source_video(conn, source_video_id=source_video_id, account_id=account_id)
    source_seconds = _require_ready(row.duration_seconds, config=config)
    lo, hi = _clamped_window(request, config=config)
    offered, note = _offer_table(
        source_seconds=source_seconds, preset=request.preset, config=config
    )

    return {
        "credits": quote_credits(source_seconds=source_seconds),
        "preset": request.preset,
        "lo_seconds": lo,
        "hi_seconds": hi,
        "offerable_candidate_counts": offered,
        "note": note,
    }


@router.post("/confirm", status_code=201)
def confirm_analysis(
    source_video_id: UUID,
    request: ConfirmRequest,
    pool: ConnectionPool = Depends(get_pool),
    ports: Ports = Depends(get_ports),
    config: Config = Depends(get_config),
    account: tuple[UUID, str] = Depends(get_current_account),
) -> dict[str, Any]:
    """AC4/AC5/AC6: confirmation is the charging event. Writes Analysis + Charge + Job
    in one transaction (D1's order), enqueues only after commit (mirrors
    source_video.py's `_create_import`; a crash in between is recovered by
    JobRunner.reconcile, KAN-120). A duplicate confirmation (D5: same preset,
    clamped window and candidate_count) collides on the Job's idempotency key before
    anything else is written, so it never reaches a second Charge -- whatever state
    that earlier Job is in, FAILED included.

    The response separates the two numbers that used to be conflated: `analysis_cost`
    is what this Analysis cost (the quote, always), and `credits_charged` is what THIS
    call moved -- 0 on a duplicate or a retry, where the balance is unchanged.
    """
    account_id, _email = account
    _require_known_preset(request.preset, config=config)

    with pool.connection() as conn:
        row = _get_owned_source_video(conn, source_video_id=source_video_id, account_id=account_id)
    source_seconds = _require_ready(row.duration_seconds, config=config)
    lo, hi = _clamped_window(request, config=config)
    offered, _note = _offer_table(
        source_seconds=source_seconds, preset=request.preset, config=config
    )
    if request.candidate_count not in offered:
        raise HTTPException(
            status_code=422, detail=config.public["copy"]["analysis"]["count_not_offered"]
        )

    credits = quote_credits(source_seconds=source_seconds)
    idempotency_key = idempotency_key_for(
        source_video_id=source_video_id,
        preset=request.preset,
        lo_seconds=lo,
        hi_seconds=hi,
        candidate_count=request.candidate_count,
    )
    now = ports.clock.now()
    job_id: UUID | None = None
    analysis_id: UUID | None = None
    charged = False

    try:
        with pool.connection() as conn:
            # KAN-115 (merged alongside this branch) made `vidrezo.db.build_pool` reset
            # autocommit on every return to the pool, so this is a backstop rather than
            # the primary defence -- the same standing `_create_import` now has. Kept
            # because this block owns the connection it just checked out, so asserting a
            # real transaction costs nothing, and because KAN-88's
            # `UnsafeConnectionForLedgerWrite` guard refuses a ledger write on an
            # autocommit connection: under autocommit the seed-2 and seed-0 advisory
            # locks below would acquire and release on their own statements and protect
            # nothing that follows them.
            conn.autocommit = False
            # Seed 2: distinct from the ledger's seed 0 and imports' seed 1 (both keyed
            # on account_id) — this one is keyed on the idempotency key itself, so it
            # serialises only concurrent confirms of the exact same (source_video,
            # preset, window, count) tuple, never unrelated confirmations.
            conn.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 2))", (idempotency_key,)
            )
            existing = store.job_by_idempotency_key(
                conn, kind=JobKind.ANALYSIS, idempotency_key=idempotency_key
            )
            if existing is not None:
                # The Charge belongs to the Analysis, not to a Job attempt. `insert_job`
                # mints `attempt + 1` once the latest attempt is FAILED, which KAN-89
                # needs so a failed import can be retried; inheriting that licence here
                # made a FAILED Job read as "no Analysis exists yet" and charged the
                # account a second time for work it had already bought. Reachable
                # whenever transcription fails (a vendor error, a worker crash).
                #
                # A FAILED attempt is paid-for work that did not run, so it earns a
                # fresh attempt against the same Analysis -- never a second Charge.
                analysis_id = existing.reference_id
                if existing.status == JobStatus.FAILED:
                    job_id = store.insert_job(
                        conn,
                        kind=JobKind.ANALYSIS,
                        payload={
                            "analysis_id": str(analysis_id),
                            "source_video_id": str(source_video_id),
                        },
                        reference_type=ANALYSIS_REFERENCE_TYPE,
                        reference_id=analysis_id,
                        idempotency_key=idempotency_key,
                        now=now,
                    )
            else:
                # Below-zero guard (AC6), under the same seed-0 lock every other
                # negative-amount write for this account already uses.
                #
                # Honest about what this lock now buys, after repair cycle 2: not
                # correctness. `insert_credit_entry` re-acquires this same lock and
                # re-checks the same predicate, and migration 0007's trigger backstops
                # both, so with `BalanceWouldGoNegative` now mapped to AC6's refusal
                # (see the handler below) removing this line changes nothing a caller
                # can observe -- measured, racing two distinct confirms against a
                # balance covering one: identical statuses, one Charge, balance 0,
                # one Analysis row, with and without it. It stays because it makes the
                # refusal happen BEFORE `insert_analysis` does work that would only be
                # rolled back, not because the money depends on it.
                conn.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (str(account_id),)
                )
                balance = store.balance_for_account(conn, account_id=account_id)
                if balance < credits:
                    raise InsufficientBalance(balance=balance, credits_required=credits)

                analysis_id = uuid4()
                store.insert_analysis(
                    conn,
                    analysis_id=analysis_id,
                    account_id=account_id,
                    source_video_id=source_video_id,
                    preset=request.preset,
                    clip_lo_seconds=lo,
                    clip_hi_seconds=hi,
                    candidate_count=request.candidate_count,
                    state=AnalysisState.CONFIRMED,
                    now=now,
                )
                store.insert_credit_entry(
                    conn,
                    account_id=account_id,
                    kind=CreditEntryKind.CHARGE,
                    amount=-credits,
                    actor="system:analysis_confirm",
                    reference_type=ANALYSIS_REFERENCE_TYPE,
                    reference_id=analysis_id,
                    note="Analysis confirmation",
                    now=now,
                    config=config,
                )
                job_id = store.insert_job(
                    conn,
                    kind=JobKind.ANALYSIS,
                    payload={
                        "analysis_id": str(analysis_id),
                        "source_video_id": str(source_video_id),
                    },
                    reference_type=ANALYSIS_REFERENCE_TYPE,
                    reference_id=analysis_id,
                    idempotency_key=idempotency_key,
                    now=now,
                )
                charged = True
    except InsufficientBalance as exc:
        raise _insufficient_balance(
            balance=exc.balance, credits_required=exc.credits_required, config=config
        ) from None
    except BalanceWouldGoNegative:
        # Structural backstop, not a live bug fix: with the seed-0 lock held across the
        # read and the write, this is unreachable today -- the route's own pre-check and
        # `insert_credit_entry`'s guard evaluate the identical predicate (`balance <
        # credits`) under the identical, reentrant lock, so whatever passes the first
        # passes the second. It is caught anyway because the two are *different exception
        # classes*, so the day anything weakens that lock -- or the two predicates drift
        # -- AC6's structured refusal would otherwise degrade into an unhandled 500 with
        # nothing in the suite to notice. Re-reads the balance on a fresh connection
        # rather than trusting the aborted one: the trigger path leaves this
        # transaction unusable, and `BalanceWouldGoNegative` carries no numbers.
        with pool.connection() as conn:
            balance = store.balance_for_account(conn, account_id=account_id)
        raise _insufficient_balance(
            balance=balance, credits_required=credits, config=config
        ) from None

    if job_id is not None:
        # No Analysis pipeline runs yet (slice 07/KAN-93 owns the handler) — nothing
        # calls drain() for this Job in this slice's tests.
        ports.queue.enqueue({"job_id": str(job_id), "kind": str(JobKind.ANALYSIS)})

    # `analysis_cost` is what this Analysis cost, always; `credits_charged` is what THIS
    # call moved, which is 0 on every no-op path (a duplicate confirm, or a retry after a
    # failed attempt). Reporting the quote for both would make a client that decremented a
    # cached balance on every 2xx double-count -- and would contradict this function's own
    # docstring, which is exactly the bug this split fixes.
    return {
        "analysis_id": str(analysis_id),
        "analysis_cost": credits,
        "credits_charged": credits if charged else 0,
    }


@router.get("/{analysis_id}/candidates")
def list_candidates(
    source_video_id: UUID,
    analysis_id: UUID,
    pool: ConnectionPool = Depends(get_pool),
    config: Config = Depends(get_config),
    account: tuple[UUID, str] = Depends(get_current_account),
) -> dict[str, Any]:
    """D5: a minimal read surface -- ranked Candidates, a derived tier, and an honest
    `requested_count`/`returned_count` (AC3: fewer than requested is stated, never
    padded), mirroring `_offer_table`'s `note` pattern. `score` (AC2) is never in this
    payload, in any form -- only `tier_for()`'s derived label.
    """
    account_id, _email = account
    with pool.connection() as conn:
        # Authorization: 404s the same way a source video owned by someone else does,
        # before this Analysis's existence (or its candidate_count) is ever revealed.
        _get_owned_source_video(conn, source_video_id=source_video_id, account_id=account_id)
        analysis = store.get_analysis(conn, analysis_id=analysis_id)
        if analysis is None or analysis.source_video_id != source_video_id:
            raise HTTPException(status_code=404, detail="Analysis not found")
        rows = store.candidates_for_analysis(conn, analysis_id=analysis_id)

    thresholds = config.setting("segmentation", "tier_thresholds")
    candidates = [
        {
            "id": str(row.id),
            "title": row.title,
            "reason": row.reason,
            "tier": tier_for(row.score, thresholds=thresholds),
            "state": row.state,
            "rank": row.rank,
            "start_seconds": row.start_seconds,
            "end_seconds": row.end_seconds,
        }
        for row in rows
    ]
    requested_count = analysis.candidate_count
    returned_count = len(candidates)
    note = None
    if returned_count < requested_count:
        note = config.public["copy"]["analysis"]["candidates_shortfall_template"].format(
            returned=returned_count, requested=requested_count
        )

    return {
        "requested_count": requested_count,
        "returned_count": returned_count,
        "note": note,
        "candidates": candidates,
    }
