"""Import/probe orchestration: ports only, no I/O of its own."""

from __future__ import annotations

from dataclasses import dataclass

from vidrezo.config import Config
from vidrezo.domain.source_video import exceeds_byte_limit, exceeds_duration_limit
from vidrezo.ports import BlobStore, Media, SourceFetch


@dataclass(frozen=True)
class ProbeOutcome:
    duration_seconds: float
    receive_failed_reason: str | None


@dataclass(frozen=True)
class FetchOutcome:
    duration_seconds: float
    bytes_fetched: int
    client: str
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


def fetch_and_probe(
    *, source_fetch: SourceFetch, config: Config, url: str, blob_key: str
) -> FetchOutcome:
    """Fetch an import-origin Source Video. May raise SourceFetchRefused (the designed
    "upload instead" fallback, AC4) — that is the caller's (handle_import's) to catch;
    this layer stays ports-only, same as complete_and_probe above.

    Repair cycle 1: bytes_fetched/duration_seconds are only known *after* the fetch
    (an import has no declared_bytes to check up front the way an upload does), so the
    same 5 GB / 3-hour Source Video limits an upload already enforces (spec story 19 —
    one rule for both origins; KAN-37's "5 GB per Source Video" backstop is that same
    number) are applied here instead — blocker 2's per-item ceiling and should-fix 5's
    duration cap are the same check, just run post-fetch rather than pre-fetch.

    Repair cycle 2: that post-fetch check alone let a fetcher pull down a file of any
    size before anything could refuse it — `max_bytes` is now also handed to the port
    itself (`YtDlpSourceFetch` passes it to yt-dlp as `max_filesize`, so a real fetch
    can be cut off mid-download), sourced from the same `server.source_video.max_bytes`
    this backstop already reads. The backstop below stays, unchanged, as the check for
    a fetcher that ignores the ceiling it was given — two independent tests each mutate
    one of these away and confirm the other still catches it (tests/test_source_video.py
    TestImportSizeAndDurationCaps).
    """
    max_height_px = config.setting("import", "max_height_px")
    max_bytes = config.setting("source_video", "max_bytes")
    result = source_fetch.fetch(
        url=url, blob_key=blob_key, max_height_px=max_height_px, max_bytes=max_bytes
    )

    max_duration_seconds = config.setting("source_video", "max_duration_seconds")
    receive_failed_reason = None
    if exceeds_byte_limit(declared_bytes=result.bytes_fetched, max_bytes=max_bytes):
        max_gb = max_bytes / (1024**3)
        receive_failed_reason = config.public["copy"]["source_video"]["too_large"].format(
            max_gb=f"{max_gb:g}"
        )
    elif exceeds_duration_limit(
        duration_seconds=result.duration_seconds, max_duration_seconds=max_duration_seconds
    ):
        max_hours = max_duration_seconds / 3600
        receive_failed_reason = config.public["copy"]["source_video"]["too_long"].format(
            max_hours=f"{max_hours:g}"
        )

    return FetchOutcome(
        duration_seconds=result.duration_seconds,
        bytes_fetched=result.bytes_fetched,
        client=result.client,
        receive_failed_reason=receive_failed_reason,
    )
