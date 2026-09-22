from __future__ import annotations

import math


def derived_chunk_threshold_seconds(
    *, vendor_byte_cap_bytes: int, encode_bitrate_bps: int, margin_ratio: float
) -> int:
    """F8: the chunk threshold is derived from the vendor byte cap and the encode
    bitrate, with a margin -- never a literal. `bytes_per_second` is the encode's own
    bitrate in bytes; the margin leaves headroom for mp3/ID3 container overhead on top
    of the raw bitrate product, since the byte cap is enforced against the encoded file
    the vendor receives, not the theoretical PCM product alone.
    """
    bytes_per_second = encode_bitrate_bps / 8
    return math.floor(vendor_byte_cap_bytes * (1 - margin_ratio) / bytes_per_second)


def chunk_windows(
    *, duration_seconds: float, threshold_seconds: int, overlap_seconds: int
) -> list[tuple[float, float]]:
    """A source at or under the threshold is one window, unchunked. Above it, uniform
    `threshold_seconds`-wide windows covering [0, duration_seconds], each consecutive
    pair overlapping by `overlap_seconds` (F9: overlap must be >= the length-window
    maximum, enforced by config-contract, not here) -- a Candidate longer than the
    overlap cannot otherwise be found whole in either chunk it straddles.
    """
    if duration_seconds <= threshold_seconds:
        return [(0.0, float(duration_seconds))]

    step = threshold_seconds - overlap_seconds
    if step <= 0:
        raise ValueError(
            f"chunk_overlap_seconds ({overlap_seconds}) must be smaller than the derived"
            f" chunk threshold ({threshold_seconds}s), or chunking never advances"
        )

    windows: list[tuple[float, float]] = []
    start = 0.0
    while start < duration_seconds:
        end = min(start + threshold_seconds, duration_seconds)
        windows.append((start, end))
        if end >= duration_seconds:
            break
        start += step
    return windows

