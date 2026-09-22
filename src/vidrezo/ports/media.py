from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from typing import Protocol

from vidrezo.ports.blob_store import BlobStore


@dataclass(frozen=True)
class ProbeResult:
    duration_seconds: float


@dataclass(frozen=True)
class AudioChunk:
    """One time-windowed, already-encoded slice of a Source Video's audio track, ready
    to hand straight to a Transcription port call — never round-tripped through
    BlobStore, since it is transient (KAN-93: chunk sizes are bounded by the vendor
    byte cap by construction, so nothing here risks worker memory the way a whole
    Source Video would)."""

    data: bytes
    duration_seconds: float


class Media(Protocol):
    def probe(self, key: str) -> ProbeResult: ...
    def extract_audio_chunk(
        self,
        key: str,
        *,
        start_seconds: float,
        duration_seconds: float,
        sample_rate_hz: int,
        channels: int,
        bitrate_bps: int,
    ) -> AudioChunk: ...


@dataclass(frozen=True)
class FfmpegMedia:
    """Shells out to ffprobe/ffmpeg against a signed URL — never pulls a 5 GB object
    through worker memory. ffmpeg is a system binary the Fargate worker image bundles;
    nothing in pyproject.toml installs it, so the test suite uses FakeMedia instead
    (tests/fakes.py) — this class, `extract_audio_chunk` included, is as unverified by
    the suite as `probe` already was (see this file's own precedent) and
    `YtDlpSourceFetch`'s real call path (ports/source_fetch.py).
    """

    blob_store: BlobStore
    url_expires_in: int = 3600

    def probe(self, key: str) -> ProbeResult:
        url = self.blob_store.signed_download_url(key, expires_in=self.url_expires_in)
        completed = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", url],
            check=True,
            capture_output=True,
            text=True,
        )
        duration = float(json.loads(completed.stdout)["format"]["duration"])
        return ProbeResult(duration_seconds=duration)

    def extract_audio_chunk(
        self,
        key: str,
        *,
        start_seconds: float,
        duration_seconds: float,
        sample_rate_hz: int,
        channels: int,
        bitrate_bps: int,
    ) -> AudioChunk:
        """KAN-93/D4: audio extraction lives on `Media`, never inside the Transcription
        adapter (spec-mvp.md assigns "extract audio" to Media). One ffmpeg call per
        chunk — `-ss`/`-t` seek directly in the source, so no whole-source intermediate
        file is ever materialized. Encode parameters (sample rate, channels, bitrate)
        are whatever the caller passes — sourced from config by the caller
        (engine/analysis.py), never a literal here. The mp3 container itself is not a
        config tunable (D3 enumerates the tunable keys exhaustively; container format
        was not among them) — pinned to match the pack's own encode assumption
        (docs/design/unit-costs.md).
        """
        url = self.blob_store.signed_download_url(key, expires_in=self.url_expires_in)
        completed = subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-ss",
                str(start_seconds),
                "-t",
                str(duration_seconds),
                "-i",
                url,
                "-vn",
                "-ar",
                str(sample_rate_hz),
                "-ac",
                str(channels),
                "-b:a",
                str(bitrate_bps),
                "-f",
                "mp3",
                "pipe:1",
            ],
            check=True,
            capture_output=True,
        )
        return AudioChunk(data=completed.stdout, duration_seconds=duration_seconds)
