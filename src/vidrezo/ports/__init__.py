"""The only places the system touches the outside world.

Six of the eight ports the spec names are defined here. The rest arrive with the slice
that first needs them.
"""

from __future__ import annotations

from dataclasses import dataclass

from vidrezo.ports.blob_store import BlobStore, NoSuchUpload, S3BlobStore, UploadPart
from vidrezo.ports.clock import Clock, SystemClock
from vidrezo.ports.mailer import Mail, Mailer, SmtpMailer
from vidrezo.ports.media import AudioChunk, FfmpegMedia, Media, ProbeResult
from vidrezo.ports.queue import JobQueue, QueueMessage, SqsJobQueue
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
    "FetchResult",
    "FfmpegMedia",
    "HttpTranscription",
    "JobQueue",
    "Mail",
    "Mailer",
    "Media",
    "NoSuchUpload",
    "Ports",
    "ProbeResult",
    "QueueMessage",
    "S3BlobStore",
    "SmtpMailer",
    "SourceFetch",
    "SourceFetchRefused",
    "SqsJobQueue",
    "SystemClock",
    "Transcription",
    "TranscriptionResult",
    "UploadPart",
    "VendorProfile",
    "Word",
    "YtDlpSourceFetch",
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
