from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from typing import Protocol

from vidrezo.ports.blob_store import BlobStore


@dataclass(frozen=True)
class ProbeResult:
    duration_seconds: float


class Media(Protocol):
    def probe(self, key: str) -> ProbeResult: ...


@dataclass(frozen=True)
class FfmpegMedia:
    """Shells out to ffprobe against a signed URL — never pulls a 5 GB object through worker
    memory. ffmpeg is a system binary the Fargate worker image bundles; nothing in
    pyproject.toml installs it, so the test suite uses FakeMedia instead (tests/fakes.py).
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
