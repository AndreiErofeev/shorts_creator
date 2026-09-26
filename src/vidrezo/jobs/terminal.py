"""The terminal transition, written by the JobRunner alone (spec-mvp.md "Money and state
integrity" 3). A handler reports -- by returning or raising -- and this decides.

Idempotent by construction, not by checking first: the task and a DLQ redrive may both
settle one failure, and the second finds every write already done or refused by
migrations/0016's one-refund index.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from psycopg import Connection

from vidrezo.domain.analysis import FailureReason
from vidrezo.domain.jobs import JobKind, JobStatus
from vidrezo.jobs import store

NO_CANDIDATES_ERROR = "no usable Candidates"


def settle(conn: Connection, *, job_id: UUID, error: str | None, now: datetime) -> bool:
    """Writes the Job's terminal state, and an Analysis's with it. Returns True when the
    Job ended failed. Runs inside the caller's transaction."""
    job = store.job_to_settle(conn, job_id=job_id)
    if job is None or job.status == JobStatus.SUCCEEDED:
        return False
    store.mark_as_terminal_writer(conn)

    if job.kind == JobKind.SEGMENTATION_RERUN and error is None:
        # KAN-105: a Re-run that replaced nothing failed, and so gives its place back.
        if store.candidates_from_job(conn, job_id=job_id) == 0:
            store.mark_failed(conn, job_id=job_id, error=NO_CANDIDATES_ERROR, now=now)
            return True

    if job.kind != JobKind.ANALYSIS:
        if error is None:
            store.mark_succeeded(conn, job_id=job_id, now=now)
            return False
        store.mark_failed(conn, job_id=job_id, error=error, now=now)
        return True

    # An Analysis fails only when it ends with zero usable Candidates -- whatever else
    # happened on the way (a critic error, guard drops, a retried malformed response).
    analysis_id = UUID(job.payload["analysis_id"])
    store.lock_analysis(conn, analysis_id=analysis_id)
    if store.usable_candidate_count(conn, analysis_id=analysis_id) > 0:
        store.mark_succeeded(conn, job_id=job_id, now=now)
        store.mark_analysis_succeeded(conn, analysis_id=analysis_id)
        return False
    reason = FailureReason.ERROR if error is not None else FailureReason.NO_CANDIDATES
    store.mark_failed(conn, job_id=job_id, error=error or NO_CANDIDATES_ERROR, now=now)
    store.mark_analysis_failed(conn, analysis_id=analysis_id, reason=reason)
    store.refund_analysis(conn, analysis_id=analysis_id, note=f"Analysis failed: {reason}", now=now)
    return True
