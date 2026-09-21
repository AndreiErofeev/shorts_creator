from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from vidrezo.ports.blob_store import BlobStore

# The internal field YouTube's own extractor tags each format with, one per client it
# tried (yt_dlp/extractor/youtube/_video.py: `STREAMING_DATA_CLIENT_NAME =
# '__yt_dlp_client'`, verified by reading the installed yt-dlp 2026.08.19 source — repair
# cycle 1, blocker 3). Not part of yt-dlp's public/stable output-template vocabulary
# (unlike `extractor_key`), so a version bump could rename or drop it without notice —
# the fallback chain in `_client_from_info` below is what keeps that from crashing a
# fetch, not from silently mislabelling one.
_YT_DLP_CLIENT_FIELD = "__yt_dlp_client"


@dataclass(frozen=True)
class FetchResult:
    duration_seconds: float
    bytes_fetched: int
    client: str


class SourceFetchRefused(Exception):
    """The platform refused the fetch (bot wall, geo-block, private video, ...).

    This is the designed fallback (AC4/spec story 17), not a crash: handle_import
    catches it, records the attempt and tells the creator to upload the file instead,
    and the Job still succeeds. `client` is whichever yt-dlp client the adapter had
    selected before the platform refused it, so the refusal stays attributable per
    platform *and* client (AC7).
    """

    def __init__(self, message: str, *, client: str) -> None:
        super().__init__(message)
        self.client = client


class SourceFetch(Protocol):
    def fetch(
        self, *, url: str, blob_key: str, max_height_px: int, max_bytes: int
    ) -> FetchResult: ...


def _client_from_info(info: dict[str, Any]) -> str:
    """The negotiated client, where yt-dlp's model has one at all (repair cycle 1,
    blocker 3): YouTube's extractor rotates among named clients (`web`, `ios`,
    `visionos`, ...) to route around its bot wall, and tags the format(s) it actually
    used with `_YT_DLP_CLIENT_FIELD` — checked on the downloaded format first, then any
    requested format, since a merged video+audio download carries it per sub-format, not
    at the top level. VK/Rutube/Dzen have no equivalent multi-client concept in yt-dlp at
    all (each is a single-implementation extractor, unlike YouTube's anti-bot-wall
    rotation) — for those, `extractor_key` (a real, stable, public info-dict field) is
    what "client" means instead, a genuine platform difference, not a shortcut. Only if
    neither is present (the internal field renamed/removed, or extraction genuinely gave
    back nothing usable) does this fall back to the literal string "yt-dlp".
    """
    for formats_key in ("requested_downloads", "requested_formats"):
        for format_info in info.get(formats_key) or []:
            client = format_info.get(_YT_DLP_CLIENT_FIELD)
            if client:
                return client
    return info.get(_YT_DLP_CLIENT_FIELD) or info.get("extractor_key") or "yt-dlp"


@dataclass(frozen=True)
class YtDlpSourceFetch:
    """Calls yt-dlp's own Python API, direct egress, no proxy (KAN-37/ADR 0002) — writes
    the fetched file to the blob key the caller already allocated at Source Video
    creation. The Python API, not the CLI, is what makes `_client_from_info` reachable at
    all: `__yt_dlp_client` is set on internal format dicts, not on anything a `--print`
    template can name.

    yt-dlp is a pip-installable pure-Python dependency (pyproject.toml), unlike
    ffmpeg's system-binary precedent (ports/media.py:22-25) — but exactly like that
    adapter, the test suite only ever exercises FakeSourceFetch (tests/fakes.py); this
    real call path, `_client_from_info` included, is as unverified by the suite as S3's
    mutating calls and FfmpegMedia already are — there is no live video this repo's test
    suite fetches to prove the exact fallback chain above against a real extraction.
    """

    blob_store: BlobStore

    def fetch(
        self, *, url: str, blob_key: str, max_height_px: int, max_bytes: int
    ) -> FetchResult:
        import yt_dlp

        with tempfile.TemporaryDirectory() as tmp:
            options = {
                "format": (
                    f"bestvideo[height<={max_height_px}]+bestaudio/best[height<={max_height_px}]"
                ),
                "outtmpl": str(Path(tmp) / "source.%(ext)s"),
                "quiet": True,
                "noprogress": True,
                "noplaylist": True,
                # Repair cycle 2, blocker "per-item ceiling enforced only after the whole
                # file is downloaded": yt-dlp's own byte ceiling, so an oversized file is
                # refused mid-download rather than fully materialized first.
                # fetch_and_probe's post-fetch check (engine/source_video.py) stays as the
                # backstop for a fetcher that ignores this option.
                "max_filesize": max_bytes,
            }
            try:
                with yt_dlp.YoutubeDL(options) as ydl:
                    info = ydl.extract_info(url, download=True)
            except yt_dlp.utils.DownloadError as error:
                raise SourceFetchRefused(str(error), client="yt-dlp") from error

            downloaded = info.get("requested_downloads") or [info]
            # Repair cycle 1, blocker E: this fetcher's format string
            # (bestvideo+bestaudio/best) yields exactly one requested_downloads entry
            # today, so `downloaded[0]` has always been safe in practice. A future
            # multi-format selector or download_ranges would add more entries; taking
            # [0] silently would undercount bytes_fetched (the 5 GB backstop's input)
            # and leave the other downloaded file(s) un-uploaded with no error at all.
            if len(downloaded) != 1:
                raise RuntimeError(
                    f"YtDlpSourceFetch expected exactly one downloaded component, got "
                    f"{len(downloaded)}; refusing to silently stat/upload only the first"
                )
            filepath = Path(downloaded[0]["filepath"])
            # KAN-116: stat, not len(data) off a materialized buffer — the file is
            # already complete on disk (yt-dlp finished writing it above), so its size on
            # disk is exactly what the old `len(data)` read off the full in-memory copy.
            # This is what feeds the 5 GB backstop and the delete-on-oversize cleanup
            # (engine/source_video.py, jobs/handlers.py) — it must stay correct even
            # though nothing here materializes the file to compute it anymore.
            bytes_fetched = filepath.stat().st_size
            with filepath.open("rb") as source:
                self.blob_store.put(blob_key, source)
            return FetchResult(
                duration_seconds=float(info.get("duration") or 0.0),
                bytes_fetched=bytes_fetched,
                client=_client_from_info(info),
            )
