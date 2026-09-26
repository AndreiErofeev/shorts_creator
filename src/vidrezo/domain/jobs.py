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


# Kinds whose handler needs only the persisted payload, so the reconciliation sweep can
# rebuild their message from the row. Mail is excluded: its token rides only the message.
REPLAYABLE_KINDS = frozenset({JobKind.IMPORT, JobKind.ANALYSIS, JobKind.SEGMENTATION_RERUN})

TERMINAL_STATUSES = frozenset({JobStatus.SUCCEEDED, JobStatus.FAILED})


def is_terminal(status: str) -> bool:
    return status in TERMINAL_STATUSES
