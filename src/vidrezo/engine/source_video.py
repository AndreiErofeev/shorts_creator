"""Import/probe orchestration: ports only, no I/O of its own."""

from __future__ import annotations

from dataclasses import dataclass

from vidrezo.config import Config
from vidrezo.domain.source_video import exceeds_duration_limit
from vidrezo.ports import BlobStore, Media


@dataclass(frozen=True)
class ProbeOutcome:
    duration_seconds: float
    receive_failed_reason: str | None


class UploadIncomplete(Exception):
    """Fewer parts landed with S3 than the declared file size implies.

    Raised instead of finalizing, so the runner marks the Job failed rather than the
    handler completing (and ffprobe possibly succeeding on) a truncated object.
    """


def complete_and_probe(
    *,
    blob_store: BlobStore,
    media: Media,
    config: Config,
    key: str,
    upload_id: str,
    expected_part_count: int,
) -> ProbeOutcome:
    part_numbers = sorted(blob_store.list_parts(key, upload_id))
    if len(part_numbers) != expected_part_count:
        raise UploadIncomplete(
            f"expected {expected_part_count} parts, S3 has {len(part_numbers)}"
        )
    blob_store.complete_multipart_upload(
        key, upload_id, [{"PartNumber": number} for number in part_numbers]
    )

    result = media.probe(key)
    max_duration_seconds = config.setting("source_video", "max_duration_seconds")
    receive_failed_reason = None
    if exceeds_duration_limit(
        duration_seconds=result.duration_seconds, max_duration_seconds=max_duration_seconds
    ):
        max_hours = max_duration_seconds / 3600
        receive_failed_reason = config.public["copy"]["source_video"]["too_long"].format(
            max_hours=f"{max_hours:g}"
        )
    return ProbeOutcome(
        duration_seconds=result.duration_seconds, receive_failed_reason=receive_failed_reason
    )
