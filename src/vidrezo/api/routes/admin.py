"""KAN-99: the admin Jobs panel -- attempts with vendor cost, cost per source hour, retry,
and the whole-Analysis refund. Every ledger entry written here carries `admin:<id>`."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, ConfigDict

from vidrezo.api import store
from vidrezo.api.deps import admin_actor, get_config, get_current_admin, get_pool, get_ports
from vidrezo.api.routes.analysis import retry_analysis
from vidrezo.config import Config
from vidrezo.domain.analysis import AnalysisState
from vidrezo.domain.jobs import REPLAYABLE_KINDS, JobKind, JobStatus
from vidrezo.ports import Ports

router = APIRouter(prefix="/admin")


def _iso(value) -> str | None:
    return value.isoformat() if value is not None else None


def _attempt_view(row: store.AdminJobAttemptRow) -> dict[str, Any]:
    took = (
        (row.finished_at - row.started_at).total_seconds()
        if row.started_at is not None and row.finished_at is not None
        else None
    )
    analysis = None
    if row.analysis_id is not None:
        analysis = {
            "id": str(row.analysis_id),
            "state": row.analysis_state,
            "refunded": row.analysis_refunded,
            # A Re-run row names its Analysis but is not where it is refunded.
            "refundable": row.kind == JobKind.ANALYSIS
            and row.analysis_state != AnalysisState.CONFIRMED
            and not row.analysis_refunded,
        }
    return {
        "id": str(row.id),
        "kind": row.kind,
        "status": row.status,
        "attempt": row.attempt,
        "queued_at": _iso(row.queued_at),
        "started_at": _iso(row.started_at),
        "finished_at": _iso(row.finished_at),
        "took_seconds": took,
        "error": row.error,
        "vendor_cost_microcents": row.vendor_cost_microcents,
        "source_video_id": str(row.source_video_id) if row.source_video_id else None,
        "account_email": row.account_email,
        "retryable": row.kind in REPLAYABLE_KINDS
        and row.status == JobStatus.FAILED
        and row.is_latest_attempt,
        "analysis": analysis,
    }


@router.get("/jobs")
def list_jobs(
    pool: ConnectionPool = Depends(get_pool),
    config: Config = Depends(get_config),
    _admin: UUID = Depends(get_current_admin),
) -> dict[str, Any]:
    with pool.connection() as conn:
        rows = store.admin_job_attempts(conn, limit=config.setting("admin", "jobs_page_size"))
    return {"jobs": [_attempt_view(row) for row in rows]}


@router.get("/job-costs")
def job_costs(
    pool: ConnectionPool = Depends(get_pool),
    config: Config = Depends(get_config),
    _admin: UUID = Depends(get_current_admin),
) -> dict[str, Any]:
    """Cost per Job (all its attempts), and the measured cost per source hour: every Job's
    cost on analysed Source Videos, over the source hours of every non-retry Analysis."""
    with pool.connection() as conn:
        rows = store.job_costs(conn)
        seconds = store.analysed_source_seconds(conn)

    analysed = {
        row.source_video_id
        for row in rows
        if row.kind == JobKind.ANALYSIS and row.source_video_id is not None
    }
    spent = sum(row.vendor_cost_microcents for row in rows if row.source_video_id in analysed)
    return {
        "jobs": [
            {
                "kind": row.kind,
                "attempts": row.attempts,
                "vendor_cost_microcents": row.vendor_cost_microcents,
                "source_video_id": str(row.source_video_id) if row.source_video_id else None,
                "source_seconds": row.source_seconds,
                "last_queued_at": _iso(row.last_queued_at),
            }
            for row in rows[: config.setting("admin", "jobs_page_size")]
        ],
        "totals": {
            "vendor_cost_microcents": spent,
            "source_seconds": seconds,
            "cost_per_source_hour_microcents": round(spent / (seconds / 3600)) if seconds else None,
        },
        "modelled_cost_per_source_hour_microcents": config.public["admin"][
            "modelled_cost_per_source_hour_microcents"
        ],
    }


@router.post("/jobs/{job_id}/retry", status_code=201)
def retry_job(
    job_id: UUID,
    pool: ConnectionPool = Depends(get_pool),
    ports: Ports = Depends(get_ports),
    config: Config = Depends(get_config),
    admin_id: UUID = Depends(get_current_admin),
) -> dict[str, Any]:
    """A new attempt of a failed Job. Only kinds whose handler runs from the persisted
    payload alone (REPLAYABLE_KINDS: import, analysis, segmentation_rerun) -- a Mail Job's
    token rides only its message. A second press returns the attempt the first one made.
    A Re-run retry bypasses the creator's allowance, as an import retry bypasses KAN-112's
    cap, but its new attempt still counts toward the Analysis's `used` Re-runs."""
    copy = config.public["copy"]["admin"]
    with pool.connection() as conn:
        job = store.get_job(conn, job_id=job_id)
        if job is None:
            raise HTTPException(status_code=404, detail=copy["job_not_found"])
        if job.kind not in REPLAYABLE_KINDS:
            raise HTTPException(status_code=409, detail=copy["retry_kind_unsupported"])
        latest = store.latest_attempt_of(conn, job=job)
        if not _retry_target_exists(conn, job=job):
            raise HTTPException(status_code=404, detail=copy["retry_target_gone"])
    if job.status != JobStatus.FAILED:
        raise HTTPException(status_code=409, detail=copy["retry_not_failed"])
    if latest.id != job.id:
        return _retry_view(latest, credits_charged=0)

    if job.kind == JobKind.ANALYSIS:
        # ADR 0001: an admin retry is a new Analysis charged again, net zero against the
        # failure's Refund. The withdrawn CTA stops nudging the creator, not the admin.
        result = retry_analysis(
            pool=pool,
            ports=ports,
            config=config,
            analysis_id=job.reference_id,
            actor=admin_actor(admin_id),
            honour_withdrawn_cta=False,
        )
        with pool.connection() as conn:
            retried = store.latest_attempt_of(conn, job=job)
        return _retry_view(retried, credits_charged=result["credits_charged"])

    # No max_attempt: the admin is an explicit override of KAN-112's creator import cap.
    with pool.connection() as conn:
        new_job_id = store.insert_job(
            conn,
            kind=job.kind,
            payload=job.payload,
            reference_type=job.reference_type,
            reference_id=job.reference_id,
            idempotency_key=job.idempotency_key,
            now=ports.clock.now(),
        )
        retried = store.get_job(conn, job_id=new_job_id)
    ports.queue.enqueue({"job_id": str(new_job_id), "kind": str(job.kind)})
    return _retry_view(retried, credits_charged=0)


def _retry_target_exists(conn, *, job: store.JobRow) -> bool:
    if job.kind == JobKind.ANALYSIS:
        analysis = store.get_analysis(conn, analysis_id=job.reference_id)
        source_video_id = analysis.source_video_id if analysis is not None else None
    else:
        source_video_id = UUID(job.payload["source_video_id"])
    return (
        source_video_id is not None
        and store.get_source_video(conn, source_video_id=source_video_id) is not None
    )


def _retry_view(job: store.JobRow, *, credits_charged: int) -> dict[str, Any]:
    return {
        "job_id": str(job.id),
        "attempt": job.attempt,
        "status": job.status,
        "analysis_id": str(job.reference_id) if job.reference_type == "analysis" else None,
        "credits_charged": credits_charged,
    }


class RefundRequest(BaseModel):
    """No amount: a Refund reverses the whole Charge or nothing (ADR 0001)."""

    model_config = ConfigDict(extra="forbid")
    note: str | None = None


@router.post("/analyses/{analysis_id}/refund")
def refund_analysis(
    analysis_id: UUID,
    request: RefundRequest | None = None,
    pool: ConnectionPool = Depends(get_pool),
    ports: Ports = Depends(get_ports),
    config: Config = Depends(get_config),
    admin_id: UUID = Depends(get_current_admin),
) -> dict[str, Any]:
    """Exactly one Refund per Analysis however often this is pressed; allowed on a
    succeeded Analysis (ADR 0001), refused while it still runs."""
    copy = config.public["copy"]["admin"]
    note = (request.note if request and request.note else None) or copy["refund_note"]
    with pool.connection() as conn, conn.transaction():
        analysis = store.get_analysis(conn, analysis_id=analysis_id)
        if analysis is None:
            raise HTTPException(status_code=404, detail=copy["analysis_not_found"])
        if analysis.state == AnalysisState.CONFIRMED:
            raise HTTPException(status_code=409, detail=copy["refund_not_finished"])
        refunded = store.refund_analysis_in_full(
            conn,
            analysis_id=analysis_id,
            actor=admin_actor(admin_id),
            note=note,
            now=ports.clock.now(),
        )
        amount = store.analysis_charge_amount(conn, analysis_id=analysis_id)
    return {"analysis_id": str(analysis_id), "refunded": refunded, "amount": amount}
