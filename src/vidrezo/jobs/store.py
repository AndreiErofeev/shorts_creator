"""Every SQL statement the JobRunner issues."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from psycopg import Connection

from vidrezo.domain.analysis import ANALYSIS_REFERENCE_TYPE, AnalysisState
from vidrezo.domain.credit_ledger import CreditEntryKind
from vidrezo.domain.jobs import JobStatus

REFUND_ACTOR = "system:job_runner"


@dataclass(frozen=True)
class ClaimedJob:
    id: UUID
    kind: str
    attempt: int
    payload: dict[str, Any]


def claim(conn: Connection, *, job_id: UUID, receipt: str, now: datetime) -> ClaimedJob | None:
    """Move a queued attempt to running. Returns None when it is already spoken for."""
    row = conn.execute(
        "UPDATE job SET status = %s, started_at = %s, queue_receipt = %s"
        " WHERE id = %s AND status = %s RETURNING id, kind, attempt, payload",
        (JobStatus.RUNNING, now, receipt, job_id, JobStatus.QUEUED),
    ).fetchone()
    if row is None:
        return None
    return ClaimedJob(id=row[0], kind=row[1], attempt=row[2], payload=row[3])


def mark_succeeded(conn: Connection, *, job_id: UUID, now: datetime) -> None:
    conn.execute(
        "UPDATE job SET status = %s, finished_at = %s WHERE id = %s AND status IN (%s, %s)",
        (JobStatus.SUCCEEDED, now, job_id, JobStatus.QUEUED, JobStatus.RUNNING),
    )


def mark_failed(conn: Connection, *, job_id: UUID, error: str, now: datetime) -> None:
    # A second observer of the same failure (DLQ redrive) keeps the first one's record.
    conn.execute(
        "UPDATE job SET status = %s, finished_at = %s, error = %s"
        " WHERE id = %s AND status IN (%s, %s)",
        (JobStatus.FAILED, now, error, job_id, JobStatus.QUEUED, JobStatus.RUNNING),
    )


@dataclass(frozen=True)
class JobToSettle:
    kind: str
    status: str
    payload: dict[str, Any]


def job_to_settle(conn: Connection, *, job_id: UUID) -> JobToSettle | None:
    row = conn.execute("SELECT kind, status, payload FROM job WHERE id = %s", (job_id,)).fetchone()
    return JobToSettle(*row) if row else None


def mark_as_terminal_writer(conn: Connection) -> None:
    """migrations/0016: the transaction-local marker the database checks before letting an
    Analysis leave `confirmed` -- which a handler's connection never carries."""
    conn.execute("SELECT set_config('vidrezo.terminal_writer', 'job_runner', true)")


def usable_candidate_count(conn: Connection, *, analysis_id: UUID) -> int:
    return conn.execute(
        "SELECT count(*) FROM candidate WHERE analysis_id = %s", (analysis_id,)
    ).fetchone()[0]


def mark_analysis_succeeded(conn: Connection, *, analysis_id: UUID) -> None:
    conn.execute(
        "UPDATE analysis SET state = %s WHERE id = %s AND state = %s",
        (AnalysisState.SUCCEEDED, analysis_id, AnalysisState.CONFIRMED),
    )


def mark_analysis_failed(conn: Connection, *, analysis_id: UUID, reason: str) -> None:
    conn.execute(
        "UPDATE analysis SET state = %s, failure_reason = %s WHERE id = %s AND state = %s",
        (AnalysisState.FAILED, reason, analysis_id, AnalysisState.CONFIRMED),
    )


def refund_analysis(conn: Connection, *, analysis_id: UUID, note: str, now: datetime) -> None:
    """Reverses the Analysis's Charge. No `if` decides whether a Refund already exists:
    `credit_entry_one_refund_per_reference` (migrations/0016) does, and a second observer's
    insert lands on ON CONFLICT DO NOTHING. Positive amount, so no below-zero check."""
    conn.execute(
        "INSERT INTO credit_entry (id, account_id, kind, amount, actor, reference_type,"
        " reference_id, note, created_at)"
        " SELECT %s, account_id, %s, -amount, %s, reference_type, reference_id, %s, %s"
        " FROM credit_entry"
        " WHERE kind = %s AND reference_type = %s AND reference_id = %s"
        " ON CONFLICT (reference_type, reference_id)"
        " WHERE kind = 'refund' AND reference_id IS NOT NULL DO NOTHING",
        (
            uuid4(),
            CreditEntryKind.REFUND,
            REFUND_ACTOR,
            note,
            now,
            CreditEntryKind.CHARGE,
            ANALYSIS_REFERENCE_TYPE,
            analysis_id,
        ),
    )
