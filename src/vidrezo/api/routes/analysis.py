from __future__ import annotations

from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Response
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
    zero_candidate_streak,
)
from vidrezo.domain.candidate import CandidateState, tier_for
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


def _open_analysis(
    conn,
    *,
    account_id: UUID,
    source_video_id: UUID,
    preset: str,
    lo: int,
    hi: int,
    candidate_count: int,
    credits: int,
    idempotency_key: str,
    retry_of: UUID | None,
    actor: str,
    now,
    config: Config,
) -> tuple[UUID, UUID | None, bool]:
    """Analysis + Charge + Job in the caller's transaction (D1's order), under the caller's
    seed-2 lock. A failure that already has its retry hands that one back uncharged, so a
    double-submitted retry charges once (`analysis_one_retry_per_failure`, 0016, is the
    backstop). Returns (analysis_id, job_id or None, charged)."""
    if retry_of is not None:
        existing_retry = store.retry_for(conn, analysis_id=retry_of)
        if existing_retry is not None:
            return existing_retry, None, False

    # Below-zero guard (AC6), under the same seed-0 lock every other negative-amount
    # write for this account uses. `insert_credit_entry` re-checks under the same
    # reentrant lock and migration 0007's trigger backstops both; this one only makes
    # the refusal happen before `insert_analysis` does work that would be rolled back.
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (str(account_id),))
    balance = store.balance_for_account(conn, account_id=account_id)
    if balance < credits:
        raise InsufficientBalance(balance=balance, credits_required=credits)

    analysis_id = uuid4()
    store.insert_analysis(
        conn,
        analysis_id=analysis_id,
        account_id=account_id,
        source_video_id=source_video_id,
        preset=preset,
        clip_lo_seconds=lo,
        clip_hi_seconds=hi,
        candidate_count=candidate_count,
        state=AnalysisState.CONFIRMED,
        now=now,
        retry_of=retry_of,
    )
    store.insert_credit_entry(
        conn,
        account_id=account_id,
        kind=CreditEntryKind.CHARGE,
        amount=-credits,
        actor=actor,
        reference_type=ANALYSIS_REFERENCE_TYPE,
        reference_id=analysis_id,
        note="Analysis retry" if retry_of is not None else "Analysis confirmation",
        now=now,
        config=config,
    )
    job_id = store.insert_job(
        conn,
        kind=JobKind.ANALYSIS,
        payload={"analysis_id": str(analysis_id), "source_video_id": str(source_video_id)},
        reference_type=ANALYSIS_REFERENCE_TYPE,
        reference_id=analysis_id,
        idempotency_key=idempotency_key,
        now=now,
    )
    return analysis_id, job_id, True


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
    anything else is written, so it never reaches a second Charge -- unless that earlier
    Job FAILED: its Analysis was refunded (KAN-96), so this is a retry, a new Analysis
    charged again.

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
            previous = (
                store.get_analysis(conn, analysis_id=existing.reference_id)
                if existing is not None and existing.status == JobStatus.FAILED
                else None
            )
            if existing is not None and (
                previous is None or previous.state != AnalysisState.FAILED
            ):
                # A live duplicate -- or a FAILED Job whose Analysis was not itself
                # refunded as failed, which is no ground for a charged retry.
                analysis_id = existing.reference_id
            else:
                # The Analysis failed and was refunded (KAN-96), so confirming the same
                # parameters again is a retry of it: a new Analysis, charged again (ADR
                # 0001) -- never free work -- and refused like the retry route once the
                # retry CTA is withdrawn.
                if (
                    previous is not None
                    and store.retry_for(conn, analysis_id=previous.id) is None
                    and _retry_withdrawn(conn, analysis=previous, config=config)
                ):
                    raise HTTPException(
                        status_code=409, detail=config.public["copy"]["analysis"]["retry_withdrawn"]
                    )
                analysis_id, job_id, charged = _open_analysis(
                    conn,
                    account_id=account_id,
                    source_video_id=source_video_id,
                    preset=request.preset,
                    lo=lo,
                    hi=hi,
                    candidate_count=request.candidate_count,
                    credits=credits,
                    idempotency_key=idempotency_key,
                    retry_of=existing.reference_id if existing is not None else None,
                    actor="system:analysis_confirm",
                    now=now,
                    config=config,
                )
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
    # call moved, which is 0 on every no-op path (a duplicate confirm). Reporting the
    # quote for both would make a client that decremented a cached balance on every 2xx
    # double-count -- and would contradict this function's own docstring, which is
    # exactly the bug this split fixes.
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
    ports: Ports = Depends(get_ports),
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
        source_video = _get_owned_source_video(
            conn, source_video_id=source_video_id, account_id=account_id
        )
        analysis = store.get_analysis(conn, analysis_id=analysis_id)
        if analysis is None or analysis.source_video_id != source_video_id:
            raise HTTPException(status_code=404, detail="Analysis not found")
        rows = store.candidates_for_analysis(conn, analysis_id=analysis_id)
        failure = _failure_view(conn, analysis=analysis, config=config)
        rerun = _rerun_view(conn, analysis=analysis, config=config)
        words_by_chunk = (
            {
                chunk.chunk_index: chunk.words
                for chunk in store.transcript_chunks(conn, analysis_id=analysis_id)
            }
            if rows
            else {}
        )

    candidates = [
        _candidate_view(row, config=config, words=_words_within(row, words_by_chunk))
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
        "state": analysis.state,
        "preset": analysis.preset,
        "requested_count": requested_count,
        "returned_count": returned_count,
        "note": note,
        "failure": failure,
        "suggestion": _suggestion(analysis, candidates, config=config),
        "preview": _preview_view(source_video, analysis, ports=ports, config=config),
        "rerun": rerun,
        "candidates": candidates,
    }


def _candidate_view(
    row: store.CandidateRow, *, config: Config, words: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    """`score` (AC2) is never in this payload, in any form -- only `tier_for()`'s label."""
    view = {
        "id": str(row.id),
        "title": row.title,
        "reason": row.reason,
        "tier": tier_for(row.score, thresholds=config.setting("segmentation", "tier_thresholds")),
        "state": row.state,
        "rank": row.rank,
        "start_seconds": row.start_seconds,
        "end_seconds": row.end_seconds,
    }
    if words is not None:
        view["words"] = words
    return view


def _words_within(
    row: store.CandidateRow, words_by_chunk: dict[int, list[dict[str, Any]]]
) -> list[dict[str, Any]]:
    """The Candidate's own words off its transcript chunk, for the caption preview overlay
    (ADR 0005). Empty once the transcript has been swept."""
    words = [
        {"text": w["text"], "start": w["start"], "end": w["end"]}
        for w in words_by_chunk.get(row.chunk_index, [])
        if w["start"] >= row.start_seconds and w["end"] <= row.end_seconds
    ]
    return sorted(words, key=lambda w: w["start"])


def _suggestion(
    analysis: store.AnalysisRow, candidates: list[dict[str, Any]], *, config: Config
) -> dict[str, Any] | None:
    """The guided state's one suggested action -- keep the top N by rank -- offered while
    every Candidate is still proposed: a Keep or Skip ends it, undoing back to all-proposed
    brings it back. Offered as soon as
    Candidates exist, without waiting for the Analysis to settle: they are committed in
    one transaction and an Analysis with any Candidate always settles succeeded."""
    if analysis.state == AnalysisState.FAILED or not candidates:
        return None
    if any(c["state"] != CandidateState.PROPOSED for c in candidates):
        return None
    top = candidates[: config.public["review"]["suggestion_count"]]
    return {"count": len(top), "candidate_ids": [c["id"] for c in top]}


def _preview_view(
    source_video: store.SourceVideoRow,
    analysis: store.AnalysisRow,
    *,
    ports: Ports,
    config: Config,
) -> dict[str, Any]:
    """ADR 0005: every Candidate plays by seeking the Source Video's one proxy. Signing is
    local computation, not an outbound call (ADR 0002). The proxy is recorded before the
    Analysis settles, so a settled Analysis without one means the encode failed."""
    copy = config.public["copy"]["review"]
    if source_video.preview_proxy_key is not None:
        url = ports.blob_store.signed_download_url(
            source_video.preview_proxy_key,
            expires_in=config.setting("preview", "url_expires_in_seconds"),
        )
        return {"status": "ready", "url": url, "note": None}
    if analysis.state == AnalysisState.CONFIRMED:
        return {"status": "pending", "url": None, "note": copy["preview_pending"]}
    return {"status": "unavailable", "url": None, "note": copy["preview_unavailable"]}


class UpdateCandidateRequest(BaseModel):
    state: Literal["proposed", "kept", "rejected"]


@router.patch("/{analysis_id}/candidates/{candidate_id}")
def update_candidate(
    source_video_id: UUID,
    analysis_id: UUID,
    candidate_id: UUID,
    request: UpdateCandidateRequest,
    pool: ConnectionPool = Depends(get_pool),
    config: Config = Depends(get_config),
    account: tuple[UUID, str] = Depends(get_current_account),
) -> dict[str, Any]:
    """Keep (`kept`) or Skip (`rejected`) a Candidate, or undo either (`proposed`)."""
    account_id, _email = account
    with pool.connection() as conn:
        _get_owned_source_video(conn, source_video_id=source_video_id, account_id=account_id)
        analysis = store.get_analysis(conn, analysis_id=analysis_id)
        candidate = store.get_candidate(conn, candidate_id=candidate_id)
        if (
            analysis is None
            or analysis.source_video_id != source_video_id
            or candidate is None
            or candidate.analysis_id != analysis_id
        ):
            raise HTTPException(status_code=404, detail="Candidate not found")
        # Lock order analysis -> candidate, as the Re-run handler's replace takes them.
        store.lock_analysis_row(conn, analysis_id=analysis_id)
        store.update_candidate_state(conn, candidate_id=candidate_id, state=request.state)
        candidate = store.get_candidate(conn, candidate_id=candidate_id)
    if candidate is None:  # replaced by a Segmentation Re-run meanwhile
        raise HTTPException(status_code=404, detail="Candidate not found")
    return _candidate_view(candidate, config=config)


def _rerun_view(conn, *, analysis: store.AnalysisRow, config: Config) -> dict[str, Any]:
    """KAN-105: the allowance, whether a Re-run can start now, and the window the current
    proposed set was found with -- the latest succeeded Re-run's, else the Analysis's."""
    jobs = store.rerun_jobs(conn, analysis_id=analysis.id)
    limit = config.setting("analysis", "max_segmentation_reruns")
    used = sum(1 for job in jobs if job.status != JobStatus.FAILED)
    in_flight = any(job.status in (JobStatus.QUEUED, JobStatus.RUNNING) for job in jobs)
    latest_succeeded = next((j for j in jobs if j.status == JobStatus.SUCCEEDED), None)
    window = (
        {key: latest_succeeded.payload[key] for key in ("preset", "lo_seconds", "hi_seconds")}
        if latest_succeeded is not None
        else {
            "preset": analysis.preset,
            "lo_seconds": analysis.clip_lo_seconds,
            "hi_seconds": analysis.clip_hi_seconds,
        }
    )
    return {
        "limit": limit,
        "used": used,
        "remaining": max(0, limit - used),
        "in_flight": in_flight,
        "available": analysis.state == AnalysisState.SUCCEEDED
        and not in_flight
        and used < limit,
        "last_failed": bool(jobs) and jobs[0].status == JobStatus.FAILED,
        "window": window,
    }


class RerunRequest(_PresetWindowRequest):
    pass


@router.post("/{analysis_id}/reruns", status_code=201)
def create_rerun(
    source_video_id: UUID,
    analysis_id: UUID,
    request: RerunRequest,
    response: Response,
    pool: ConnectionPool = Depends(get_pool),
    ports: Ports = Depends(get_ports),
    config: Config = Depends(get_config),
    account: tuple[UUID, str] = Depends(get_current_account),
) -> dict[str, Any]:
    """KAN-105: a free Segmentation Re-run on the cached transcript, in any length window.
    No Credit moves. A request while one is queued or running returns that one (200)."""
    account_id, _email = account
    _require_known_preset(request.preset, config=config)
    lo, hi = _clamped_window(request, config=config)
    copy = config.public["copy"]["review"]
    with pool.connection() as conn:
        _get_owned_source_video(conn, source_video_id=source_video_id, account_id=account_id)
        analysis = store.get_analysis(conn, analysis_id=analysis_id)
        if analysis is None or analysis.source_video_id != source_video_id:
            raise HTTPException(status_code=404, detail="Analysis not found")
        try:
            job_id, created = store.insert_segmentation_rerun(
                conn,
                analysis_id=analysis_id,
                payload={
                    "analysis_id": str(analysis_id),
                    "source_video_id": str(source_video_id),
                    "preset": request.preset,
                    "lo_seconds": lo,
                    "hi_seconds": hi,
                },
                max_reruns=config.setting("analysis", "max_segmentation_reruns"),
                now=ports.clock.now(),
            )
        except store.RerunNotAvailable:
            raise HTTPException(status_code=409, detail=copy["rerun_not_available"]) from None
        except store.RerunAllowanceSpent:
            raise HTTPException(status_code=409, detail=copy["rerun_spent"]) from None
    if created:
        ports.queue.enqueue({"job_id": str(job_id), "kind": str(JobKind.SEGMENTATION_RERUN)})
    else:
        response.status_code = 200
    return {"job_id": str(job_id), "created": created}


def _retry_withdrawn(conn, *, analysis: store.AnalysisRow, config: Config) -> bool:
    outcomes = store.analysis_outcomes_through(
        conn, source_video_id=analysis.source_video_id, created_at=analysis.created_at
    )
    threshold = config.setting("analysis", "retry_cta_withdrawn_after_zero_candidate")
    return zero_candidate_streak(outcomes) >= threshold


def _failure_view(conn, *, analysis: store.AnalysisRow, config: Config) -> dict[str, Any] | None:
    """A failed Analysis leads with one action -- retry -- until the source has come back
    empty `retry_cta_withdrawn_after_zero_candidate` times running; then a plain statement
    replaces it. Exactly one of `retry_cta`/`statement` is set."""
    if analysis.state != AnalysisState.FAILED:
        return None
    copy = config.public["copy"]["analysis"]
    withdrawn = _retry_withdrawn(conn, analysis=analysis, config=config)
    return {
        "note": copy["failed_refunded"],
        "retry_cta": None if withdrawn else copy["retry_cta"],
        "statement": copy["retry_withdrawn"] if withdrawn else None,
        "retried_by": _str_or_none(store.retry_for(conn, analysis_id=analysis.id)),
    }


def _str_or_none(value: UUID | None) -> str | None:
    return str(value) if value is not None else None


@router.post("/{analysis_id}/retry", status_code=201)
def retry_analysis_route(
    source_video_id: UUID,
    analysis_id: UUID,
    pool: ConnectionPool = Depends(get_pool),
    ports: Ports = Depends(get_ports),
    config: Config = Depends(get_config),
    account: tuple[UUID, str] = Depends(get_current_account),
) -> dict[str, Any]:
    """The failed-Analysis CTA. Same response shape as confirm."""
    account_id, _email = account
    with pool.connection() as conn:
        _get_owned_source_video(conn, source_video_id=source_video_id, account_id=account_id)
        analysis = store.get_analysis(conn, analysis_id=analysis_id)
    if analysis is None or analysis.source_video_id != source_video_id:
        raise HTTPException(status_code=404, detail="Analysis not found")
    return retry_analysis(
        pool=pool,
        ports=ports,
        config=config,
        analysis_id=analysis_id,
        actor="system:analysis_retry",
        honour_withdrawn_cta=True,
    )


def retry_analysis(
    *,
    pool: ConnectionPool,
    ports: Ports,
    config: Config,
    analysis_id: UUID,
    actor: str,
    honour_withdrawn_cta: bool,
) -> dict[str, Any]:
    """A retry is a new Analysis with the failed one's parameters, charged again (ADR
    0001); net zero against the failure's Refund. Shared with the admin path (KAN-99),
    which passes an `admin:` actor and `honour_withdrawn_cta=False` -- the withdrawn CTA
    stops the creator being nudged, not the admin acting."""
    copy = config.public["copy"]["analysis"]
    now = ports.clock.now()
    job_id: UUID | None = None
    try:
        with pool.connection() as conn:
            conn.autocommit = False
            failed = store.get_analysis(conn, analysis_id=analysis_id)
            source_video = store.get_source_video(conn, source_video_id=failed.source_video_id)
            credits = quote_credits(
                source_seconds=_require_ready(source_video.duration_seconds, config=config)
            )
            idempotency_key = idempotency_key_for(
                source_video_id=failed.source_video_id,
                preset=failed.preset,
                lo_seconds=failed.clip_lo_seconds,
                hi_seconds=failed.clip_hi_seconds,
                candidate_count=failed.candidate_count,
            )
            # The confirm route's seed-2 lock, on the same key: a retry and a re-confirm
            # of the same parameters serialise against each other.
            conn.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 2))", (idempotency_key,)
            )
            if failed.state != AnalysisState.FAILED:
                raise HTTPException(status_code=409, detail=copy["retry_not_available"])
            if (
                honour_withdrawn_cta
                and store.retry_for(conn, analysis_id=analysis_id) is None
                and _retry_withdrawn(conn, analysis=failed, config=config)
            ):
                raise HTTPException(status_code=409, detail=copy["retry_withdrawn"])
            retry_id, job_id, charged = _open_analysis(
                conn,
                account_id=failed.account_id,
                source_video_id=failed.source_video_id,
                preset=failed.preset,
                lo=failed.clip_lo_seconds,
                hi=failed.clip_hi_seconds,
                candidate_count=failed.candidate_count,
                credits=credits,
                idempotency_key=idempotency_key,
                retry_of=analysis_id,
                actor=actor,
                now=now,
                config=config,
            )
    except InsufficientBalance as exc:
        raise _insufficient_balance(
            balance=exc.balance, credits_required=exc.credits_required, config=config
        ) from None
    except BalanceWouldGoNegative:
        with pool.connection() as conn:
            balance = store.balance_for_account(conn, account_id=failed.account_id)
        raise _insufficient_balance(
            balance=balance, credits_required=credits, config=config
        ) from None

    if job_id is not None:
        ports.queue.enqueue({"job_id": str(job_id), "kind": str(JobKind.ANALYSIS)})
    return {
        "analysis_id": str(retry_id),
        "analysis_cost": credits,
        "credits_charged": credits if charged else 0,
    }
