from __future__ import annotations

from dataclasses import dataclass

from vidrezo.domain.jobs import JobStatus


@dataclass(frozen=True)
class LatestJob:
    status: str


def stage_for(
    *,
    latest_job: LatestJob | None,
    duration_seconds: float | None,
    receive_failed_reason: str | None,
) -> str:
    """A pure mapping from a Source Video's own row plus its latest Job to a stage key.

    The key indexes `[public.stages]` in defaults.toml — callers render it, never an
    internal status code.
    """
    if receive_failed_reason is not None:
        return "receive_failed"
    if latest_job is None:
        return "receiving"
    if latest_job.status == JobStatus.FAILED:
        return "receive_failed"
    if latest_job.status == JobStatus.SUCCEEDED and duration_seconds is not None:
        return "ready"
    return "received"


def exceeds_byte_limit(*, declared_bytes: int, max_bytes: int) -> bool:
    return declared_bytes > max_bytes


def exceeds_duration_limit(*, duration_seconds: float, max_duration_seconds: int) -> bool:
    return duration_seconds > max_duration_seconds
