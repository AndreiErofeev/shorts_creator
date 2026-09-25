from __future__ import annotations

import math
from dataclasses import dataclass

from vidrezo.domain.jobs import JobStatus


@dataclass(frozen=True)
class LatestJob:
    status: str


@dataclass(frozen=True)
class LatestImport:
    status: str
    attempt: int


def stage_for(
    *,
    latest_job: LatestJob | None,
    duration_seconds: float | None,
    receive_failed_reason: str | None,
    latest_analysis_job: LatestJob | None = None,
) -> str:
    """A pure mapping from a Source Video's own row plus its latest Job to a stage key.

    The key indexes `[public.stages]` in defaults.toml — callers render it, never an
    internal status code.

    `latest_job` is the Import Job; `latest_analysis_job` the latest Analysis Job across
    this Source Video's Analyses. A queued or running Analysis turns "ready" into
    "analyzing"; a finished one leaves "ready" (KAN-93/D1 — the overloaded "ready" is a
    known follow-up).
    """
    if receive_failed_reason is not None:
        return "receive_failed"
    if latest_job is None:
        return "receiving"
    if latest_job.status == JobStatus.FAILED:
        return "receive_failed"
    if latest_job.status == JobStatus.SUCCEEDED and duration_seconds is not None:
        if latest_analysis_job is not None and latest_analysis_job.status in (
            JobStatus.QUEUED,
            JobStatus.RUNNING,
        ):
            return "analyzing"
        return "ready"
    return "received"


def import_attempts_exhausted(*, latest_import: LatestImport | None, max_attempts: int) -> bool:
    """KAN-112: only a failed attempt can be retried, so only a failed one at the cap is
    terminal."""
    return (
        latest_import is not None
        and latest_import.status == JobStatus.FAILED
        and latest_import.attempt >= max_attempts
    )


def exceeds_byte_limit(*, declared_bytes: int, max_bytes: int) -> bool:
    return declared_bytes > max_bytes


def exceeds_duration_limit(*, duration_seconds: float, max_duration_seconds: int) -> bool:
    return duration_seconds > max_duration_seconds


def part_count(declared_bytes: int, part_size_bytes: int) -> int:
    """How many multipart-upload parts a file of this declared size needs.

    The single source of truth for both what the API presigns (create, resume) and what
    the import Job requires to be actually present before it will finalize the upload.
    """
    return max(1, math.ceil(declared_bytes / part_size_bytes))
