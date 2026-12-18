"""In-memory, deterministic stand-ins for the ports the test suite needs."""

from __future__ import annotations

import dataclasses
import io
import itertools
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, BinaryIO

from vidrezo.ports.blob_store import NoSuchUpload
from vidrezo.ports.mailer import Mail
from vidrezo.ports.media import (
    AudioChunk,
    PreviewProxyFailed,
    PreviewProxySpec,
    ProbeResult,
    SceneCutWindow,
)
from vidrezo.ports.queue import QueueMessage
from vidrezo.ports.segmentation import (
    CritiqueResult,
    MalformedSegmentationResponse,
    RawCandidate,
    SegmentationResult,
    TranscriptLine,
)
from vidrezo.ports.source_fetch import FetchResult, SourceFetchRefused
from vidrezo.ports.transcription import TranscriptionResult, Word


@dataclass
class FakeClock:
    moment: datetime = datetime(2026, 9, 16, 12, 0, tzinfo=UTC)

    def now(self) -> datetime:
        return self.moment

    def advance(self, seconds: float) -> None:
        self.moment += timedelta(seconds=seconds)


@dataclass
class FakeMailer:
    sent: list[Mail] = field(default_factory=list)
    fail_with: Exception | None = None

    def send(self, mail: Mail) -> None:
        if self.fail_with is not None:
            raise self.fail_with
        self.sent.append(mail)

    def only(self) -> Mail:
        assert len(self.sent) == 1, f"expected exactly one mail, got {len(self.sent)}"
        return self.sent[0]


@dataclass
class _Enqueued:
    receipt: str
    body: dict[str, Any]
    in_flight: bool = False
    receive_count: int = 0
    reason: str | None = None


@dataclass
class FakeJobQueue:
    messages: list[_Enqueued] = field(default_factory=list)
    dead_lettered: list[tuple[dict[str, Any], str]] = field(default_factory=list)
    visibility_extensions: list[tuple[str, int]] = field(default_factory=list)
    # SQS's redrive policy: a message received more than this many times without being
    # acked moves to the dead-letter queue instead of being delivered. None = no policy.
    max_receive_count: int | None = None
    dead_letter_messages: list[_Enqueued] = field(default_factory=list)
    _receipts: itertools.count = field(default_factory=lambda: itertools.count(1))

    def enqueue(self, body: dict[str, Any]) -> None:
        self.messages.append(_Enqueued(receipt=f"receipt-{next(self._receipts)}", body=dict(body)))

    def receive(self, max_messages: int) -> list[QueueMessage]:
        delivered = []
        for message in [m for m in self.messages if not m.in_flight]:
            message.receive_count += 1
            if self.max_receive_count is not None and (
                message.receive_count > self.max_receive_count
            ):
                self.messages.remove(message)
                self._to_dead_letter_queue(message.body, "redrive policy exceeded")
                continue
            message.in_flight = True
            delivered.append(message)
            if len(delivered) == max_messages:
                break
        return [QueueMessage(receipt=m.receipt, body=dict(m.body)) for m in delivered]

    # KAN-98: scriptable heartbeat failure (SQS refusing ChangeMessageVisibility).
    extend_visibility_raises: bool = False

    def extend_visibility(self, receipt: str, seconds: int) -> None:
        if self.extend_visibility_raises:
            raise RuntimeError("ChangeMessageVisibility refused")
        self.visibility_extensions.append((receipt, seconds))

    def ack(self, receipt: str) -> None:
        self.messages = [m for m in self.messages if m.receipt != receipt]

    def dead_letter(self, message: QueueMessage, reason: str) -> None:
        self.dead_lettered.append((dict(message.body), reason))
        self._to_dead_letter_queue(message.body, reason)
        self.ack(message.receipt)

    def _to_dead_letter_queue(self, body: dict[str, Any], reason: str) -> None:
        self.dead_letter_messages.append(
            _Enqueued(receipt=f"dlq-receipt-{next(self._receipts)}", body=dict(body), reason=reason)
        )

    def receive_dead_letters(self, max_messages: int) -> list[QueueMessage]:
        available = [m for m in self.dead_letter_messages if not m.in_flight][:max_messages]
        for message in available:
            message.in_flight = True
        return [
            QueueMessage(receipt=m.receipt, body=dict(m.body), reason=m.reason) for m in available
        ]

    def ack_dead_letter(self, receipt: str) -> None:
        self.dead_letter_messages = [m for m in self.dead_letter_messages if m.receipt != receipt]

    def duplicate_dead_letters(self) -> None:
        """The DLQ is SQS too, so at-least-once: every message on it arrives a second time."""
        for message in list(self.dead_letter_messages):
            self._to_dead_letter_queue(message.body, message.reason or "")

    def redeliver_all(self) -> None:
        """SQS is at-least-once: hand every delivered message back a second time."""
        for message in self.messages:
            message.in_flight = False

    def bodies(self, kind: str | None = None) -> list[dict[str, Any]]:
        return [m.body for m in self.messages if kind is None or m.body.get("kind") == kind]


# --- Source Video (KAN-89) -----------------------------------------------------------


@dataclass
class FakeBlobStore:
    objects: dict[str, bytes] = field(default_factory=dict)
    multipart_uploads: dict[str, list[int]] = field(default_factory=dict)
    aborted: list[str] = field(default_factory=list)
    content_types: dict[str, str | None] = field(default_factory=dict)
    _upload_ids: itertools.count = field(default_factory=lambda: itertools.count(1))

    def put(self, key: str, source: BinaryIO, *, content_type: str | None = None) -> None:
        self.content_types[key] = content_type
        # KAN-116: read in bounded chunks, like upload_fileobj would, rather than
        # source.read() with no size — a whole-file .read() here would silently
        # reintroduce the full-materialization bug in the one place the tests look, even
        # though nothing downstream distinguishes the two ways of arriving at the same
        # bytes.
        chunks = []
        while chunk := source.read(64 * 1024):
            chunks.append(chunk)
        self.objects[key] = b"".join(chunks)

    def get(self, key: str) -> bytes:
        return self.objects[key]

    def create_multipart_upload(self, key: str) -> str:
        upload_id = f"upload-{next(self._upload_ids)}"
        self.multipart_uploads[upload_id] = []
        return upload_id

    def presign_part(self, key: str, upload_id: str, part_number: int) -> str:
        return f"https://fake-s3/{key}?uploadId={upload_id}&partNumber={part_number}"

    def list_parts(self, key: str, upload_id: str) -> list[int]:
        # Real S3 raises NoSuchUpload from ListParts once an upload is finalized or
        # aborted; complete_multipart_upload/abort_multipart_upload below both drop the
        # upload_id for exactly that reason, so this models the same failure.
        if upload_id not in self.multipart_uploads:
            raise NoSuchUpload(f"no such upload: {upload_id}")
        return sorted(self.multipart_uploads[upload_id])

    def complete_multipart_upload(
        self, key: str, upload_id: str, parts: list[dict[str, Any]]
    ) -> None:
        del self.multipart_uploads[upload_id]
        self.objects[key] = b""

    def abort_multipart_upload(self, key: str, upload_id: str) -> None:
        self.aborted.append(upload_id)
        del self.multipart_uploads[upload_id]

    def signed_download_url(self, key: str, *, expires_in: int) -> str:
        return f"https://fake-s3/{key}?expiresIn={expires_in}"

    def delete(self, key: str) -> None:
        self.objects.pop(key, None)

    def mark_parts_uploaded(self, upload_id: str, part_numbers: list[int]) -> None:
        """Test-only: simulate the browser having landed these parts with S3 directly."""
        self.multipart_uploads[upload_id] = sorted(
            set(self.multipart_uploads[upload_id]) | set(part_numbers)
        )


@dataclass
class FakeMedia:
    probed_duration_seconds: float = 60.0
    extracted: list[dict[str, Any]] = field(default_factory=list)
    # KAN-95: scriptable scene-cut results, keyed by call index across every
    # `scene_cuts()` call this fake receives (0-based; the last entry repeats for calls
    # beyond the list) -- same shape as FakeSegmentation's `responses`. Defaults to no
    # cuts found anywhere, so scene-snap is a silent no-op unless a test scripts it.
    scene_cut_windows: list[SceneCutWindow] = field(
        default_factory=lambda: [SceneCutWindow(cuts=[], cpu_seconds=0.0)]
    )
    scene_cut_calls: list[dict[str, Any]] = field(default_factory=list)
    # Review r3 BLOCKER: scriptable adapter failure -- every `scene_cuts()` call raises
    # instead of returning, exactly the shape a real network blip on the signed URL or
    # an opencv/PySceneDetect error would take, so a test can drive the fault-isolation
    # path (jobs/handlers.py's try/except around the port call) without needing a real
    # broken adapter.
    scene_cuts_raises: bool = False
    # KAN-98: scriptable proxy encode. Failure at start (could not launch) or at wait
    # (encode failed / timed out); `preview_proxy_heartbeats` heartbeats a long encode sends
    # while awaited, after `on_preview_wait` runs (a test's hook into the moment between
    # the Candidates committing and the Analysis settling). `preview_proxy_abandoned`
    # counts encodes cancelled before they finished.
    blob_store: Any = None
    preview_proxy_calls: list[dict[str, Any]] = field(default_factory=list)
    preview_proxy_abandoned: int = 0
    preview_proxy_start_fails: bool = False
    preview_proxy_encode_fails: bool = False
    preview_proxy_heartbeats: int = 0
    on_preview_wait: Any = None

    def probe(self, key: str) -> ProbeResult:
        return ProbeResult(duration_seconds=self.probed_duration_seconds)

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
        call = {
            "key": key,
            "start_seconds": start_seconds,
            "duration_seconds": duration_seconds,
            "sample_rate_hz": sample_rate_hz,
            "channels": channels,
            "bitrate_bps": bitrate_bps,
        }
        self.extracted.append(call)
        # The chunk's own start travels in the bytes so FakeTranscription can tell chunks
        # apart without a side channel.
        return AudioChunk(data=f"{start_seconds}".encode(), duration_seconds=duration_seconds)

    def scene_cuts(self, key: str, *, windows: list[tuple[float, float]]) -> list[SceneCutWindow]:
        if self.scene_cuts_raises:
            raise RuntimeError("scene detection adapter failed")
        results = []
        for window in windows:
            self.scene_cut_calls.append({"key": key, "window": window})
            index = min(len(self.scene_cut_calls) - 1, len(self.scene_cut_windows) - 1)
            results.append(self.scene_cut_windows[index])
        return results

    def start_preview_proxy(self, key: str, *, spec: PreviewProxySpec) -> _FakePreviewEncode:
        self.preview_proxy_calls.append({"key": key, **dataclasses.asdict(spec)})
        if self.preview_proxy_start_fails:
            raise RuntimeError("ffmpeg could not be launched")
        return _FakePreviewEncode(media=self)


@dataclass
class _FakePreviewEncode:
    media: FakeMedia
    finished: bool = False
    cancelled: bool = False

    def wait(self, *, heartbeat) -> None:
        if self.media.on_preview_wait is not None:
            self.media.on_preview_wait()
        for _ in range(self.media.preview_proxy_heartbeats):
            heartbeat()
        if self.media.preview_proxy_encode_fails:
            raise PreviewProxyFailed("preview proxy encode exited 1")
        self.finished = True

    def open(self) -> BinaryIO:
        return io.BytesIO(b"proxy-mp4")

    def cancel(self) -> None:
        if not self.finished and not self.cancelled:
            self.media.preview_proxy_abandoned += 1
        self.cancelled = True


# --- Import (KAN-91) -------------------------------------------------------------------


@dataclass
class FakeSourceFetch:
    """Deterministic stand-in for yt-dlp. Script per-URL outcomes: `results[url]` for a
    successful fetch, `refusals[url]` (the client that refused) for a bot-wall refusal —
    scripted per URL rather than a single global `fail_with` (FakeMailer's shape) because
    a single test often needs both a happy-path platform and a refused one side by side.
    `calls` records every invocation so a test can assert what max_height_px (AC5),
    max_bytes (repair cycle 2) and blob_key it was actually called with.

    `blob_store` is wired in (tests/conftest.py's `source_fetch` fixture passes the same
    instance `ports.blob_store` uses) so a successful fetch actually `put`s something,
    same as the real adapter does before returning — otherwise a test could never prove
    fetch_and_probe's rejected-oversized-import path deletes it again.
    """

    blob_store: Any = field(default_factory=FakeBlobStore)
    results: dict[str, FetchResult] = field(default_factory=dict)
    refusals: dict[str, str] = field(default_factory=dict)
    calls: list[dict[str, Any]] = field(default_factory=list)
    default_result: FetchResult = field(
        default_factory=lambda: FetchResult(
            duration_seconds=60.0, bytes_fetched=1_000_000, client="visionos"
        )
    )

    def fetch(self, *, url: str, blob_key: str, max_height_px: int, max_bytes: int) -> FetchResult:
        self.calls.append(
            {
                "url": url,
                "blob_key": blob_key,
                "max_height_px": max_height_px,
                "max_bytes": max_bytes,
            }
        )
        if url in self.refusals:
            raise SourceFetchRefused(f"refused: {url}", client=self.refusals[url])
        self.blob_store.put(blob_key, io.BytesIO(b"fake-fetched-bytes"))
        return self.results.get(url, self.default_result)


# --- Transcription (KAN-93) ------------------------------------------------------------


def _fixture_words() -> list[Word]:
    """KAN-94's original four words (0.0-1.4s) are still exactly what the default
    fixture candidate's quotes match -- KAN-95 appends trailing filler words so the
    duration-clamp guard (D3) has real word data to extend into, the same way a real
    transcript chunk always does. Nothing about which words the quote match itself
    finds changes."""
    return [
        Word(text="Привет", start=0.0, end=0.42),
        Word(text="и", start=0.42, end=0.5),
        Word(text="добро", start=0.5, end=0.81),
        Word(text="пожаловать", start=0.81, end=1.4),
        Word(text="сегодня", start=5.0, end=5.5),
        Word(text="мы", start=5.5, end=5.7),
        Word(text="поговорим", start=5.7, end=6.3),
        Word(text="о", start=10.0, end=10.1),
        Word(text="важном", start=10.1, end=10.6),
        Word(text="деле", start=15.0, end=15.4),
        Word(text="и", start=20.0, end=20.1),
        Word(text="закончим", start=20.1, end=20.7),
        Word(text="здесь", start=30.5, end=31.0),
        Word(text="ладно", start=31.0, end=31.4),
    ]


@dataclass
class FakeTranscription:
    """Returns the same chunk-relative fixture words for every chunk, detecting
    `detected_language` unless a hint is given. `fail_on_calls` holds the 1-based call
    numbers that raise instead, so a test can fail chunk N of attempt 1 and let the retry
    through. `calls` records every call's hint and chunk start (FakeMedia puts it in the
    audio bytes)."""

    detected_language: str = "ru"
    words: list[Word] = field(default_factory=_fixture_words)
    vendor_cost_microcents: int = 2_250
    fail_on_calls: set[int] = field(default_factory=set)
    calls: list[dict[str, Any]] = field(default_factory=list)

    def transcribe(
        self,
        *,
        audio: bytes,
        audio_duration_seconds: float,
        language_hint: str | None,
        prompt: str | None,
    ) -> TranscriptionResult:
        self.calls.append(
            {"chunk_start": float(audio.decode()), "language_hint": language_hint, "prompt": prompt}
        )
        if len(self.calls) in self.fail_on_calls:
            raise RuntimeError("vendor returned 503")
        return TranscriptionResult(
            words=list(self.words),
            language=language_hint or self.detected_language,
            vendor_cost_microcents=self.vendor_cost_microcents,
            cost_source="vendor",
        )


# --- Segmentation (KAN-94) ---------------------------------------------------------


def _fixture_raw_candidate() -> RawCandidate:
    """Matches `_fixture_words()` above: "Привет и" pins the start, "добро пожаловать"
    the end, both inside the one line four words makes at the default words_per_line."""
    return RawCandidate(
        start_idx=0,
        end_idx=0,
        title="Тестовый заголовок",
        start_quote="Привет и",
        end_quote="добро пожаловать",
        reason="Обоснование",
        score=85,
    )


@dataclass
class FakeSegmentation:
    """Scriptable Segmentation port. `responses` scripts `segment()`'s return value by
    call index (one call per transcript chunk across a whole test, 0-based; the last
    entry repeats for calls beyond the list, same shape as FakeTranscription's `words`).
    `critique_responses` does the same for `critique()` -- left empty, `critique()`
    echoes back the boundary it was given (no extension proposed). `fail_on_calls`
    (1-based, counted across `segment()` calls only) raises a transport-style error
    instead of returning; `malformed_on_calls` is the same idea but raises
    `MalformedSegmentationResponse` (D13: what `OpenRouterSegmentation` itself raises,
    at the adapter boundary, on a response that doesn't parse to the schema), so a test
    can drive the malformed-retry path instead of the raise-and-fail
    one. `critique_fail_on_calls` is `fail_on_calls`'s counterpart for `critique()`
    calls. `calls`/`critique_calls` record every invocation's arguments for assertion.
    `vendor_cost_microcents`/`critique_vendor_cost_microcents` (KAN-123) are what every
    `segment()`/`critique()` call reports as billed, malformed ones included; 0 by default
    so a test asserting transcription cost alone is not disturbed."""

    responses: list[SegmentationResult] = field(
        default_factory=lambda: [SegmentationResult(candidates=[_fixture_raw_candidate()])]
    )
    critique_responses: list[CritiqueResult] = field(default_factory=list)
    fail_on_calls: set[int] = field(default_factory=set)
    malformed_on_calls: set[int] = field(default_factory=set)
    critique_fail_on_calls: set[int] = field(default_factory=set)
    calls: list[dict[str, Any]] = field(default_factory=list)
    critique_calls: list[dict[str, Any]] = field(default_factory=list)
    vendor_cost_microcents: int = 0
    critique_vendor_cost_microcents: int = 0

    def segment(
        self,
        *,
        lines: list[TranscriptLine],
        language: str,
        lo_seconds: int,
        hi_seconds: int,
        candidate_count: int,
    ) -> SegmentationResult:
        self.calls.append(
            {
                "lines": lines,
                "language": language,
                "lo_seconds": lo_seconds,
                "hi_seconds": hi_seconds,
                "candidate_count": candidate_count,
            }
        )
        if len(self.calls) in self.fail_on_calls:
            raise RuntimeError("segmentation vendor returned 503")
        if len(self.calls) in self.malformed_on_calls:
            error = MalformedSegmentationResponse("missing key: 'title'")
            error.vendor_cost_microcents = self.vendor_cost_microcents
            raise error
        index = min(len(self.calls) - 1, len(self.responses) - 1)
        return dataclasses.replace(
            self.responses[index], vendor_cost_microcents=self.vendor_cost_microcents
        )

    def critique(
        self, *, lines: list[TranscriptLine], start_idx: int, end_idx: int, language: str
    ) -> CritiqueResult:
        self.critique_calls.append(
            {"lines": lines, "start_idx": start_idx, "end_idx": end_idx, "language": language}
        )
        if len(self.critique_calls) in self.critique_fail_on_calls:
            raise RuntimeError("segmentation vendor returned malformed critique JSON")
        cost = self.critique_vendor_cost_microcents
        if not self.critique_responses:
            return CritiqueResult(
                start_idx=start_idx,
                end_idx=end_idx,
                start_quote="",
                end_quote="",
                vendor_cost_microcents=cost,
            )
        index = min(len(self.critique_calls) - 1, len(self.critique_responses) - 1)
        return dataclasses.replace(self.critique_responses[index], vendor_cost_microcents=cost)


# --- Guard-chain fixtures (KAN-95) ------------------------------------------------------

_ENGINE_FIXTURES_DIR = Path(__file__).parent / "fixtures" / "engine"


def load_transcript(name: str) -> list[Word]:
    """Synthetic RU/EN word-timestamped transcripts, built by the seeded
    tests/fixtures/engine/generate.py: random pseudo-words in the shape of a Whisper
    run (word timings, pauses, long silences, unpunctuated stretches, hyphen-split
    compound words), which is what the guards are tested against. Word text carries a leading space
    in the ASR schema (`"w": " word"`); stripped here so it matches this repo's
    `Word` shape."""
    data = json.loads((_ENGINE_FIXTURES_DIR / name / "transcript.json").read_text())
    return [
        Word(text=w["w"].strip(), start=w["s"], end=w["e"])
        for segment in data["segments"]
        for w in segment["words"]
    ]


def load_candidates(name: str) -> list[RawCandidate]:
    """The candidate set generate.py builds over the same fixture transcript: line
    ranges and quotes as an LLM returns them, one quote fuzzy, several spans under the
    30s floor, one past the last line. Only the fields `RawCandidate` takes."""
    data = json.loads((_ENGINE_FIXTURES_DIR / name / "candidates.json").read_text())
    return [
        RawCandidate(
            start_idx=c["start_idx"],
            end_idx=c["end_idx"],
            title=c["title"],
            start_quote=c["start_quote"],
            end_quote=c["end_quote"],
            reason=c["reason"],
            score=c["score"],
        )
        for c in data["candidates"]
    ]
