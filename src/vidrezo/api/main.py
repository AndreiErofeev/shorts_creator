"""ASGI entrypoint: `uvicorn vidrezo.api.main:app`."""

from __future__ import annotations

import os
from collections.abc import Sequence

import boto3

from vidrezo.api.app import create_app
from vidrezo.config import load_config
from vidrezo.db import build_pool
from vidrezo.ports import Ports, S3BlobStore, SqsJobQueue, SystemClock
from vidrezo.ports.mailer import Mail, Mailer
from vidrezo.ports.media import (
    AudioChunk,
    Media,
    PreviewProxyEncode,
    PreviewProxySpec,
    ProbeResult,
    SceneCutWindow,
)
from vidrezo.ports.segmentation import (
    CritiqueResult,
    Segmentation,
    SegmentationResult,
    TranscriptLine,
)
from vidrezo.ports.source_fetch import FetchResult, SourceFetch
from vidrezo.ports.transcription import Transcription, TranscriptionResult


class ApiHasNoMailer(Mailer):
    """ADR 0002: the API never sends mail — a Mail Job does."""

    def send(self, mail: Mail) -> None:
        raise RuntimeError("the API must not send mail; enqueue a Mail Job")


class ApiHasNoMedia(Media):
    """ffmpeg lives only on the worker image; the import Job's handler probes, not the API."""

    def probe(self, key: str) -> ProbeResult:
        raise RuntimeError("the API must not probe media; an import Job does")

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
        raise RuntimeError("the API must not extract audio; an Analysis Job does")

    def scene_cuts(
        self, key: str, *, windows: Sequence[tuple[float, float]]
    ) -> list[SceneCutWindow]:
        raise RuntimeError("the API must not detect scene cuts; an Analysis Job does")

    def start_preview_proxy(
        self, key: str, *, proxy_key: str, spec: PreviewProxySpec
    ) -> PreviewProxyEncode:
        raise RuntimeError("the API must not encode a preview proxy; an Analysis Job does")


class ApiHasNoSourceFetch(SourceFetch):
    """yt-dlp egress is exactly the vendor call ADR 0002 keeps off the API; the import
    Job's handler fetches, not the API (KAN-91 D6)."""

    def fetch(self, *, url: str, blob_key: str, max_height_px: int, max_bytes: int) -> FetchResult:
        raise RuntimeError("the API must not fetch source media; an import Job does")


class ApiHasNoTranscription(Transcription):
    """ASR is a vendor call ADR 0002 keeps off the API; the Analysis Job transcribes."""

    def transcribe(
        self,
        *,
        audio: bytes,
        audio_duration_seconds: float,
        language_hint: str | None,
        prompt: str | None,
    ) -> TranscriptionResult:
        raise RuntimeError("the API must not transcribe; an Analysis Job does")


class ApiHasNoSegmentation(Segmentation):
    """OpenRouter is a vendor call ADR 0002 keeps off the API; the Analysis Job segments."""

    def segment(
        self,
        *,
        lines: list[TranscriptLine],
        language: str,
        lo_seconds: int,
        hi_seconds: int,
        candidate_count: int,
    ) -> SegmentationResult:
        raise RuntimeError("the API must not segment; an Analysis Job does")

    def critique(
        self, *, lines: list[TranscriptLine], start_idx: int, end_idx: int, language: str
    ) -> CritiqueResult:
        raise RuntimeError("the API must not segment; an Analysis Job does")


def build_app():
    config = load_config()
    return create_app(
        pool=build_pool(os.environ["VIDREZO_DATABASE_URL"]),
        ports=Ports(
            clock=SystemClock(),
            mailer=ApiHasNoMailer(),
            queue=SqsJobQueue(
                client=boto3.client("sqs"),
                queue_url=os.environ["VIDREZO_QUEUE_URL"],
                dead_letter_queue_url=os.environ["VIDREZO_DEAD_LETTER_QUEUE_URL"],
            ),
            # Presigning (create_multipart_upload, presign_part) is local SigV4 math and S3
            # is one of the two endpoints ADR 0002 leaves the API — legal here, unlike Mailer.
            blob_store=S3BlobStore(
                client=boto3.client("s3"),
                bucket=os.environ["VIDREZO_MEDIA_BUCKET"],
                multipart_threshold_bytes=config.setting("blob_store", "multipart_threshold_bytes"),
                multipart_chunksize_bytes=config.setting("blob_store", "multipart_chunksize_bytes"),
                max_concurrency=config.setting("blob_store", "max_concurrency"),
            ),
            media=ApiHasNoMedia(),
            source_fetch=ApiHasNoSourceFetch(),
            transcription=ApiHasNoTranscription(),
            segmentation=ApiHasNoSegmentation(),
        ),
        config=config,
    )


app = build_app()
