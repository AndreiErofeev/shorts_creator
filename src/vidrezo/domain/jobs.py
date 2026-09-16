from __future__ import annotations

from enum import StrEnum


class JobKind(StrEnum):
    IMPORT = "import"
    ANALYSIS = "analysis"
    SEGMENTATION_RERUN = "segmentation_rerun"
    RENDER = "render"
    MAIL = "mail"


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


TERMINAL_STATUSES = frozenset({JobStatus.SUCCEEDED, JobStatus.FAILED})


def is_terminal(status: str) -> bool:
    return status in TERMINAL_STATUSES
