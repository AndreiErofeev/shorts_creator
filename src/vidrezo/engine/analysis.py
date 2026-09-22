"""Analysis transcription: plan chunks, transcribe one chunk into absolute time. Ports
only, no I/O of its own (mirrors engine/source_video.py) — the handler owns the loop, so
each paid chunk commits before the next is attempted.

D8 scope fence: no Candidates, no Segmentation, no seam dedupe. A word inside an overlap
legitimately appears in both chunks (spec-mvp.md: "Chunks rank globally; seam duplicates
fall to the overlap guard").
"""

from __future__ import annotations

from dataclasses import dataclass

from vidrezo.config import Config
from vidrezo.domain.transcription import chunk_windows, derived_chunk_threshold_seconds
from vidrezo.ports import Media, Transcription, Word


@dataclass(frozen=True)
class ChunkTranscript:
    start_seconds: float
    end_seconds: float
    words: list[Word]  # absolute to the Source Video, not to the chunk
    language: str
    vendor_cost_microcents: int
    cost_source: str


def chunk_threshold_seconds(config: Config) -> int:
    return derived_chunk_threshold_seconds(
        vendor_byte_cap_bytes=config.setting("transcription", "vendor_byte_cap_bytes"),
        encode_bitrate_bps=config.setting("transcription", "encode_bitrate_bps"),
        margin_ratio=config.setting("transcription", "chunk_threshold_margin_ratio"),
    )


def plan_chunks(*, config: Config, duration_seconds: float) -> list[tuple[float, float]]:
    return chunk_windows(
        duration_seconds=duration_seconds,
        threshold_seconds=chunk_threshold_seconds(config),
        overlap_seconds=config.setting("transcription", "chunk_overlap_seconds"),
    )


def transcribe_chunk(
    *,
    media: Media,
    transcription: Transcription,
    config: Config,
    key: str,
    window: tuple[float, float],
    language_hint: str | None,
) -> ChunkTranscript:
    start_seconds, end_seconds = window
    chunk = media.extract_audio_chunk(
        key,
        start_seconds=start_seconds,
        duration_seconds=end_seconds - start_seconds,
        sample_rate_hz=config.setting("transcription", "encode_sample_rate_hz"),
        channels=config.setting("transcription", "encode_channels"),
        bitrate_bps=config.setting("transcription", "encode_bitrate_bps"),
    )
    result = transcription.transcribe(
        audio=chunk.data,
        audio_duration_seconds=chunk.duration_seconds,
        language_hint=language_hint,
        prompt=None,
    )
    return ChunkTranscript(
        start_seconds=start_seconds,
        end_seconds=end_seconds,
        words=[
            Word(text=word.text, start=word.start + start_seconds, end=word.end + start_seconds)
            for word in result.words
        ],
        language=result.language or language_hint or "",
        vendor_cost_microcents=result.vendor_cost_microcents,
        cost_source=result.cost_source,
    )
