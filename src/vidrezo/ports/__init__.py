"""The only places the system touches the outside world.

Seven of the eight ports the spec names are defined here; KAN-94 adds Segmentation, the
last one.
"""

from __future__ import annotations

from dataclasses import dataclass

from vidrezo.ports.blob_store import BlobStore, NoSuchUpload, S3BlobStore, UploadPart
from vidrezo.ports.clock import Clock, SystemClock
from vidrezo.ports.mailer import Mail, Mailer, SmtpMailer
from vidrezo.ports.media import (
    AudioChunk,
    FfmpegMedia,
    Media,
    PreviewProxyEncode,
    PreviewProxyFailed,
    PreviewProxySpec,
    ProbeResult,
    SceneCutWindow,
)
from vidrezo.ports.queue import JobQueue, QueueMessage, SqsJobQueue
from vidrezo.ports.segmentation import (
    CritiqueResult,
    MissingReasoningTokens,
    OpenRouterSegmentation,
    RawCandidate,
    Segmentation,
    SegmentationResult,
    TranscriptLine,
    reasoning_tokens_for,
)
from vidrezo.ports.source_fetch import (
    FetchResult,
    SourceFetch,
    SourceFetchRefused,
    YtDlpSourceFetch,
)
from vidrezo.ports.transcription import (
    HttpTranscription,
    Transcription,
    TranscriptionResult,
    VendorProfile,
    Word,
    vendor_profile_from_config,
)

__all__ = [
    "AudioChunk",
    "BlobStore",
    "Clock",
    "CritiqueResult",
    "FetchResult",
    "FfmpegMedia",
    "HttpTranscription",
    "JobQueue",
    "Mail",
    "Mailer",
    "Media",
    "MissingReasoningTokens",
    "NoSuchUpload",
    "OpenRouterSegmentation",
    "Ports",
    "PreviewProxyEncode",
    "PreviewProxyFailed",
    "PreviewProxySpec",
    "ProbeResult",
    "QueueMessage",
    "RawCandidate",
    "S3BlobStore",
    "SceneCutWindow",
    "Segmentation",
    "SegmentationResult",
    "SmtpMailer",
    "SourceFetch",
    "SourceFetchRefused",
    "SqsJobQueue",
    "SystemClock",
    "Transcription",
    "TranscriptionResult",
    "TranscriptLine",
    "UploadPart",
    "VendorProfile",
    "Word",
    "YtDlpSourceFetch",
    "reasoning_tokens_for",
    "vendor_profile_from_config",
]


@dataclass(frozen=True)
class Ports:
    clock: Clock
    mailer: Mailer
    queue: JobQueue
    blob_store: BlobStore
    media: Media
    source_fetch: SourceFetch
    transcription: Transcription
    segmentation: Segmentation
