from __future__ import annotations

import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from vidrezo.ports.blob_store import BlobStore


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
    def fetch(self, *, url: str, blob_key: str, max_height_px: int) -> FetchResult: ...


@dataclass(frozen=True)
class YtDlpSourceFetch:
    """Shells out to yt-dlp, direct egress, no proxy (KAN-37/ADR 0002) — writes the
    fetched file to the blob key the caller already allocated at Source Video creation.

    yt-dlp is a pip-installable pure-Python dependency (pyproject.toml), unlike
    ffmpeg's system-binary precedent (ports/media.py:22-25) — but exactly like that
    adapter, the test suite only ever exercises FakeSourceFetch (tests/fakes.py); this
    real call path is as unverified by the suite as S3's mutating calls and FfmpegMedia
    already are. yt-dlp's own client selection/rotation (its default became `visionos`
    on 2026-07-20, per KAN-37) is left to yt-dlp itself, not pinned here.
    """

    blob_store: BlobStore

    def fetch(self, *, url: str, blob_key: str, max_height_px: int) -> FetchResult:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "source"
            completed = subprocess.run(
                [
                    "yt-dlp",
                    "-f",
                    f"bestvideo[height<={max_height_px}]+bestaudio/best[height<={max_height_px}]",
                    "--print",
                    "after_move:%(duration)s",
                    "-o",
                    str(target),
                    url,
                ],
                capture_output=True,
                text=True,
            )
            if completed.returncode != 0:
                raise SourceFetchRefused(
                    completed.stderr.strip() or "yt-dlp refused the fetch", client="yt-dlp"
                )
            data = target.read_bytes()
            self.blob_store.put(blob_key, data)
            duration_seconds = float(completed.stdout.strip() or 0.0)
            return FetchResult(
                duration_seconds=duration_seconds, bytes_fetched=len(data), client="yt-dlp"
            )
