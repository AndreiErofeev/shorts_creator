"""Every SQL statement the JobRunner issues."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from psycopg import Connection

from vidrezo.domain.jobs import JobStatus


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
        "UPDATE job SET status = %s, finished_at = %s WHERE id = %s",
        (JobStatus.SUCCEEDED, now, job_id),
    )


def mark_failed(conn: Connection, *, job_id: UUID, error: str, now: datetime) -> None:
    conn.execute(
        "UPDATE job SET status = %s, finished_at = %s, error = %s WHERE id = %s",
        (JobStatus.FAILED, now, error, job_id),
    )
