from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import BinaryIO, Protocol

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


@dataclass(frozen=True)
class SceneCutWindow:
    """One `scene_cuts()` window's result: the detected cut timestamps (absolute
    seconds into the Source Video) inside that window, and the CPU seconds the real
    detector spent finding them — KAN-95/D7: "CPU cost is measured, not assumed", so
    the guard chain always has a real number to write into `guard_moves`, whether or
    not the window contained a cut."""

    cuts: list[float]
    cpu_seconds: float


@dataclass(frozen=True)
class PreviewProxySpec:
    """ADR 0005's proxy parameters, sourced from `[server.preview]` by the caller.
    `max_encode_seconds` bounds the whole encode from its start; past it the encode is
    killed and reported failed, so a stalled proxy never holds an Analysis open."""

    width: int
    height: int
    video_bitrate_bps: int
    audio_bitrate_bps: int
    gop_seconds: float
    x264_preset: str
    audio_channels: int
    bufsize_multiplier: float
    input_stall_timeout_seconds: int
    max_encode_seconds: float


class PreviewProxyFailed(Exception):
    """The encode itself failed or ran past its bound -- preview is unavailable, the
    Analysis is unaffected. Anything else raised out of `wait` (a heartbeat error) is not
    this, and must propagate."""


class PreviewProxyEncode(Protocol):
    """A proxy encode running alongside the rest of the Analysis (ADR 0005). `wait` blocks
    until the encode finishes, calling `heartbeat` while it waits, and raises
    PreviewProxyFailed on failure or timeout; `open` reads the finished proxy; `cancel`
    kills a running encode and discards its output -- idempotent, always called last."""

    def wait(self, *, heartbeat: Callable[[], None]) -> None: ...
    def open(self) -> BinaryIO: ...
    def cancel(self) -> None: ...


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
    def scene_cuts(
        self, key: str, *, windows: Sequence[tuple[float, float]]
    ) -> list[SceneCutWindow]: ...
    def start_preview_proxy(self, key: str, *, spec: PreviewProxySpec) -> PreviewProxyEncode: ...


@dataclass
class _FfmpegProxyEncode:
    process: subprocess.Popen
    output_path: str
    stderr: BinaryIO
    poll_seconds: float
    deadline: float  # time.monotonic()

    def wait(self, *, heartbeat: Callable[[], None]) -> None:
        try:
            while True:
                # Finished is finished: the bound only limits an encode still running.
                returncode = self.process.poll()
                if returncode is not None:
                    break
                remaining = self.deadline - time.monotonic()
                if remaining <= 0:
                    raise PreviewProxyFailed("preview proxy encode ran past max_encode_seconds")
                try:
                    returncode = self.process.wait(timeout=min(self.poll_seconds, remaining))
                    break
                except subprocess.TimeoutExpired:
                    heartbeat()
        except BaseException:
            self._kill()
            raise
        if returncode != 0:
            self.stderr.seek(0)
            tail = self.stderr.read()[-500:].decode(errors="replace")
            raise PreviewProxyFailed(f"preview proxy encode exited {returncode}: {tail}")

    def open(self) -> BinaryIO:
        return open(self.output_path, "rb")

    def cancel(self) -> None:
        self._kill()
        if not self.stderr.closed:
            self.stderr.close()
        try:
            os.unlink(self.output_path)
        except FileNotFoundError:
            pass

    def _kill(self) -> None:
        if self.process.poll() is None:
            self.process.kill()
            self.process.wait()


@dataclass(frozen=True)
class FfmpegMedia:
    """Shells out to ffprobe/ffmpeg against a signed URL — never pulls a 5 GB object
    through worker memory. ffmpeg is a system binary the Fargate worker image bundles;
    nothing in pyproject.toml installs it, so the test suite uses FakeMedia instead
    (tests/fakes.py) — this class, `extract_audio_chunk` included, is as unverified by
    the suite as `probe` already was (see this file's own precedent) and
    `YtDlpSourceFetch`'s real call path (ports/source_fetch.py).

    `scene_cuts` (KAN-95/D7) is the one exception: it is real-adapter tested
    (tests/test_segmentation.py's scene-snap real-detector test, skipped when
    ffmpeg/scenedetect aren't available) against a tiny synthetic ffmpeg-generated
    video, since ADR 0003's own CPU-cost claim needed a measured number, not an
    assumed one, and PySceneDetect (unlike ffprobe/ffmpeg-the-binaries) is a pinned
    Python dependency this suite can actually import.
    """

    blob_store: BlobStore
    url_expires_in: int = 3600
    scene_adaptive_threshold: float = 3.0
    # review r2 nit: AdaptiveDetector's own constructor default (0.7.1) was previously
    # accepted implicitly -- the README's tunables rule wants it stated, like
    # scene_adaptive_threshold's own default already is.
    scene_min_scene_len: int = 15
    preview_poll_seconds: float = 30.0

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

    def scene_cuts(
        self, key: str, *, windows: Sequence[tuple[float, float]]
    ) -> list[SceneCutWindow]:
        """D7: PySceneDetect's AdaptiveDetector, run only on the given windows (the
        guard chain passes +-`scene_snap_window_seconds` around each surviving
        Candidate boundary) — never a full-source scan (ADR 0003's whole point: ~13
        CPU-s per Analysis, not ~10 CPU-s per source minute). One `open_video` for the
        whole call (KAN-95 brief S3: repeated opens, not repeated detection, dominate
        the cost at this window size) with a `seek()` + fresh `SceneManager` per
        window, so one window's leftover state can never leak into the next's cut
        list. Imported lazily so importing this module never requires scenedetect to
        be installed in an environment that only exercises FakeMedia."""
        from scenedetect import SceneManager, open_video
        from scenedetect.detectors import AdaptiveDetector

        url = self.blob_store.signed_download_url(key, expires_in=self.url_expires_in)
        video = open_video(url, backend="opencv")
        results: list[SceneCutWindow] = []
        for start_seconds, end_seconds in windows:
            window_start = max(0.0, start_seconds)
            window_duration = max(0.0, end_seconds - window_start)
            manager = SceneManager()
            manager.add_detector(
                AdaptiveDetector(
                    adaptive_threshold=self.scene_adaptive_threshold,
                    min_scene_len=self.scene_min_scene_len,
                )
            )
            cpu_before = time.process_time()
            if window_duration > 0:
                video.seek(window_start)
                manager.detect_scenes(video=video, duration=window_duration)
            cpu_seconds = time.process_time() - cpu_before
            cuts = [timecode.seconds for timecode in manager.get_cut_list(show_warning=False)]
            results.append(SceneCutWindow(cuts=cuts, cpu_seconds=cpu_seconds))
        return results

    def start_preview_proxy(self, key: str, *, spec: PreviewProxySpec) -> PreviewProxyEncode:
        """ADR 0005: started before transcription and awaited after segmentation, so the
        encode runs in the wall clock the task already spends blocked on vendor APIs.
        Letterboxed into width x height so every source, any codec or orientation, comes
        out as the one playback format. Written to a local temp file first: `+faststart`
        rewrites the file after encoding, which a pipe cannot do. The input URL is signed
        to outlive the encode bound; `-rw_timeout` fails a stalled read instead of hanging.
        Unverified by the suite, like `probe` (see the class docstring)."""
        url = self.blob_store.signed_download_url(
            key, expires_in=int(spec.max_encode_seconds) + self.url_expires_in
        )
        width, height = spec.width, spec.height
        handle, output_path = tempfile.mkstemp(suffix=".mp4")
        os.close(handle)
        stderr = None
        try:
            stderr = tempfile.TemporaryFile()
            process = subprocess.Popen(
                [
                    "ffmpeg", "-v", "error", "-y",
                    "-rw_timeout", str(spec.input_stall_timeout_seconds * 1_000_000),
                    "-i", url,
                    "-vf",
                    f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
                    f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1",
                    "-c:v", "libx264", "-preset", spec.x264_preset,
                    "-profile:v", "high", "-pix_fmt", "yuv420p",
                    "-b:v", str(spec.video_bitrate_bps),
                    "-maxrate", str(spec.video_bitrate_bps),
                    "-bufsize", str(int(spec.video_bitrate_bps * spec.bufsize_multiplier)),
                    "-force_key_frames", f"expr:gte(t,n_forced*{spec.gop_seconds})",
                    "-c:a", "aac", "-b:a", str(spec.audio_bitrate_bps),
                    "-ac", str(spec.audio_channels),
                    "-movflags", "+faststart",
                    output_path,
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=stderr,
            )
        except BaseException:
            if stderr is not None:
                stderr.close()
            os.unlink(output_path)
            raise
        return _FfmpegProxyEncode(
            process=process,
            output_path=output_path,
            stderr=stderr,
            poll_seconds=self.preview_poll_seconds,
            deadline=time.monotonic() + spec.max_encode_seconds,
        )
