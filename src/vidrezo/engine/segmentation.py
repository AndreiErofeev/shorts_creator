"""Segmentation: build the numbered transcript lines a chunk's Candidates are proposed
against, fuzzy-match the generator's verbatim quotes back to word timestamps (ported
from the KAN-13 prototype's `find_quote`/`_norm` -- Whisper RU has no punctuation and
splits hyphenated words, which is why the schema is index+quote, not index alone), rank
every chunk's raw proposals globally, and run the optional critic pass. Ports only, no
I/O of its own (mirrors engine/analysis.py).

D2 scope fence: `start`/`end` here are the raw quote-to-word-timestamp match, with no
0.15s pad, no duration clamp, no overlap dedupe, no pause/scene-change snap -- the guard
chain (KAN-95) owns those, on top of these raw values.
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Sequence
from dataclasses import dataclass

from vidrezo.domain.candidate import CriticVerdict, apply_critic_extension
from vidrezo.ports.segmentation import (
    CritiqueResult,
    RawCandidate,
    Segmentation,
    SegmentationResult,
    TranscriptLine,
)
from vidrezo.ports.transcription import Word


@dataclass(frozen=True)
class Line:
    index: int
    start: float
    end: float
    text: str
    words: tuple[Word, ...]


@dataclass(frozen=True)
class MatchedCandidate:
    chunk_index: int
    start_line_idx: int
    end_line_idx: int
    title: str
    reason: str
    score: int
    start_quote: str
    end_quote: str
    start_seconds: float
    end_seconds: float
    match_start_ratio: float
    match_end_ratio: float
    snap: str


def build_lines(words: Sequence[Word], *, words_per_line: int) -> list[Line]:
    """Whisper gives words, not sentences -- lines are fixed-size word batches, numbered
    the way the prototype's ASR-native segments were. Only the batch size is a design
    choice (`server.segmentation.words_per_line`); the matching below works over the flat
    word list regardless of how lines are cut."""
    lines: list[Line] = []
    for start in range(0, len(words), words_per_line):
        batch = tuple(words[start : start + words_per_line])
        if not batch:
            continue
        lines.append(
            Line(
                index=len(lines),
                start=batch[0].start,
                end=batch[-1].end,
                text=" ".join(word.text for word in batch),
                words=batch,
            )
        )
    return lines


def _norm(word: str) -> str:
    return re.sub(r"[^\w]+", "", word.lower())


def _find_quote(
    words: Sequence[Word], quote: str, lo: int, hi: int, *, from_end: bool, threshold: float
) -> tuple[float | None, float]:
    """Character-level fuzzy match over variable-length word spans (ported from the
    KAN-13 prototype's `find_quote`): robust to ASR tokenization that splits hyphenated
    words across two tokens. Returns (timestamp, ratio); timestamp is None below
    `threshold` (`server.segmentation.quote_match_threshold`), so the caller falls back
    to the line boundary."""
    target = "".join(_norm(w) for w in quote.split())
    if not target:
        return None, 0.0
    target_word_count = len([w for w in quote.split() if _norm(w)])
    best_ratio, best_index, best_span = 0.0, None, 0
    for index in range(lo, hi):
        for span in range(max(1, target_word_count - 2), target_word_count + 4):
            if index + span > hi:
                break
            candidate = "".join(_norm(words[i].text) for i in range(index, index + span))
            ratio = difflib.SequenceMatcher(None, candidate, target).ratio()
            if ratio > best_ratio:
                best_ratio, best_index, best_span = ratio, index, span
    if best_ratio < threshold or best_index is None:
        return None, best_ratio
    matched = words[best_index + best_span - 1] if from_end else words[best_index]
    return (matched.end if from_end else matched.start), best_ratio


def _match_window(lines: Sequence[Line], start_line_idx: int, end_line_idx: int) -> tuple[int, int]:
    """One line of margin either side (ported from the prototype's
    `first[max(0, ai-1)] .. first[min(len(segs), ai+2)]`) -- slack for a quote that spills
    a word or two across the line boundary this file invents."""
    first_line = max(0, start_line_idx - 1)
    last_line = min(len(lines) - 1, end_line_idx + 1)
    words_before = sum(len(line.words) for line in lines[:first_line])
    words_through = sum(len(line.words) for line in lines[: last_line + 1])
    return words_before, words_through


def _match_candidate(
    raw: RawCandidate,
    *,
    lines: Sequence[Line],
    flat_words: Sequence[Word],
    chunk_index: int,
    quote_match_threshold: float,
    title_max_len: int,
    reason_max_len: int,
) -> MatchedCandidate:
    start_line_idx = max(0, min(raw.start_idx, len(lines) - 1))
    end_line_idx = max(start_line_idx, min(raw.end_idx, len(lines) - 1))
    lo, hi = _match_window(lines, start_line_idx, end_line_idx)

    quoted_start, start_ratio = _find_quote(
        flat_words, raw.start_quote, lo, hi, from_end=False, threshold=quote_match_threshold
    )
    quoted_end, end_ratio = _find_quote(
        flat_words, raw.end_quote, lo, hi, from_end=True, threshold=quote_match_threshold
    )

    start_seconds = quoted_start if quoted_start is not None else lines[start_line_idx].start
    end_seconds = quoted_end if quoted_end is not None else lines[end_line_idx].end
    snap = (
        ("quote" if quoted_start is not None else "line")
        + "/"
        + ("quote" if quoted_end is not None else "line")
    )

    return MatchedCandidate(
        chunk_index=chunk_index,
        start_line_idx=start_line_idx,
        end_line_idx=end_line_idx,
        # r2 round-2 MAJOR: enforced here, not only in the adapter's private parse --
        # this is the one place every Segmentation implementation's output passes
        # through, so the invariant (DB candidate_score_check; storage/response size)
        # holds regardless of which port implementation produced `raw`.
        title=raw.title[:title_max_len],
        reason=raw.reason[:reason_max_len],
        score=max(0, min(100, raw.score)),
        start_quote=raw.start_quote,
        end_quote=raw.end_quote,
        start_seconds=start_seconds,
        end_seconds=end_seconds,
        match_start_ratio=round(start_ratio, 2),
        match_end_ratio=round(end_ratio, 2),
        snap=snap,
    )


def match_candidates(
    raw_candidates: Sequence[RawCandidate],
    *,
    lines: Sequence[Line],
    flat_words: Sequence[Word],
    chunk_index: int,
    quote_match_threshold: float,
    title_max_len: int,
    reason_max_len: int,
) -> list[MatchedCandidate]:
    """Pure matching, no port call: fuzzy-matches every raw proposal's quotes back to
    word timestamps, and clamps score/title/reason to the DB/storage invariants
    (r2 round-2 MAJOR: this, not `OpenRouterSegmentation`'s private parse, is the one
    place every `Segmentation` implementation's output passes through, so a
    `RawCandidate(score=150)` from any adapter -- real or fake -- can never reach
    `insert_candidate` and abort the whole insert loop over one bad candidate). Split
    out from `segment_chunk` (D13 fix 1) so the handler's per-chunk malformed-response
    retry can wrap only the port call, not this -- a future bug in here must fail
    loudly like any other engine bug, not get silently reclassified as "the vendor sent
    bad data". A raw proposal that resolves to a non-positive duration (a malformed
    quote pair) is dropped here rather than crashing the whole Analysis -- the same
    "still succeeds" ethos spec-mvp.md gives guard-dropped Candidates, one step
    earlier."""
    matched = [
        _match_candidate(
            raw,
            lines=lines,
            flat_words=flat_words,
            chunk_index=chunk_index,
            quote_match_threshold=quote_match_threshold,
            title_max_len=title_max_len,
            reason_max_len=reason_max_len,
        )
        for raw in raw_candidates
    ]
    return [candidate for candidate in matched if candidate.end_seconds > candidate.start_seconds]


def segment_chunk(
    *,
    segmentation: Segmentation,
    words: Sequence[Word],
    language: str,
    lo_seconds: int,
    hi_seconds: int,
    candidate_count: int,
    words_per_line: int,
    chunk_index: int,
    quote_match_threshold: float,
    title_max_len: int,
    reason_max_len: int,
) -> list[MatchedCandidate]:
    """One Segmentation call for this chunk's transcript, then `match_candidates`.
    Engine-level convenience (and test seam) that combines both steps; the handler
    itself calls the port and `match_candidates` separately so it can classify a
    malformed-response retry without also catching matching bugs (D13 fix 1)."""
    lines = build_lines(words, words_per_line=words_per_line)
    if not lines:
        return []
    result: SegmentationResult = segmentation.segment(
        lines=[TranscriptLine(line.index, line.start, line.end, line.text) for line in lines],
        language=language,
        lo_seconds=lo_seconds,
        hi_seconds=hi_seconds,
        candidate_count=candidate_count,
    )
    return match_candidates(
        result.candidates,
        lines=lines,
        flat_words=words,
        chunk_index=chunk_index,
        quote_match_threshold=quote_match_threshold,
        title_max_len=title_max_len,
        reason_max_len=reason_max_len,
    )


def rank_globally(
    candidates: Sequence[MatchedCandidate], *, candidate_count: int
) -> list[MatchedCandidate]:
    """spec-mvp.md: "Chunks rank globally" -- the LLM only ranks within its own chunk's
    window, so the cross-chunk order is score, highest first, truncated to what was
    requested (D4/AC3: fewer than requested is returned as-is, never padded)."""
    return sorted(candidates, key=lambda c: c.score, reverse=True)[:candidate_count]


def critique_candidate(
    *,
    segmentation: Segmentation,
    words: Sequence[Word],
    candidate: MatchedCandidate,
    language: str,
    words_per_line: int,
    quote_match_threshold: float,
    title_max_len: int,
    reason_max_len: int,
) -> CriticVerdict:
    """D3: one call per Candidate. The critic sees the same line window the generator's
    own quote match used (its clip, plus one line of margin either side to have somewhere
    to extend into) and proposes new quotes; `apply_critic_extension` -- not this response
    verbatim -- is what actually enforces extend-only."""
    lines = build_lines(words, words_per_line=words_per_line)
    proposal: CritiqueResult = segmentation.critique(
        lines=[TranscriptLine(line.index, line.start, line.end, line.text) for line in lines],
        start_idx=candidate.start_line_idx,
        end_idx=candidate.end_line_idx,
        language=language,
    )
    matched = _match_candidate(
        RawCandidate(
            start_idx=proposal.start_idx,
            end_idx=proposal.end_idx,
            title=candidate.title,
            start_quote=proposal.start_quote,
            end_quote=proposal.end_quote,
            reason=candidate.reason,
            score=candidate.score,
        ),
        lines=lines,
        flat_words=words,
        chunk_index=candidate.chunk_index,
        quote_match_threshold=quote_match_threshold,
        title_max_len=title_max_len,
        reason_max_len=reason_max_len,
    )
    return apply_critic_extension(
        original_start=candidate.start_seconds,
        original_end=candidate.end_seconds,
        proposed_start=matched.start_seconds,
        proposed_end=matched.end_seconds,
    )
