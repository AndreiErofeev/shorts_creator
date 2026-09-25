"""Every SQL statement the JobRunner issues."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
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


def take_stale_queued(
    conn: Connection,
    *,
    kinds: Iterable[str],
    older_than: timedelta,
    limit: int,
    now: datetime,
) -> list[tuple[UUID, str]]:
    """Stamp and return queued Jobs whose last enqueue is older than `older_than`.

    Only `queued` rows qualify: running and terminal attempts are never touched. SKIP
    LOCKED lets two concurrent sweeps split the work instead of both taking it.
    """
    rows = conn.execute(
        "UPDATE job SET reenqueued_at = %s WHERE id IN ("
        " SELECT id FROM job WHERE status = %s AND kind = ANY(%s)"
        " AND COALESCE(reenqueued_at, queued_at) <= %s"
        " ORDER BY queued_at LIMIT %s FOR UPDATE SKIP LOCKED"
        ") RETURNING id, kind",
        (now, JobStatus.QUEUED, list(kinds), now - older_than, limit),
    ).fetchall()
    return [(row[0], row[1]) for row in rows]
