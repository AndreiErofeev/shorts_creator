"""Segmentation: build the numbered transcript lines a chunk's Candidates are proposed
against, fuzzy-match the generator's verbatim quotes back to word timestamps (ported
from the KAN-13 prototype's `find_quote`/`_norm` -- Whisper RU has no punctuation and
splits hyphenated words, which is why the schema is index+quote, not index alone), rank
every chunk's raw proposals globally, and run the optional critic pass. Ports only, no
I/O of its own (mirrors engine/analysis.py).

D2 scope fence: `start`/`end` here are the raw quote-to-word-timestamp match, with no
0.15s pad, no duration clamp, no overlap dedupe, no pause/scene-change snap -- the guard
chain (KAN-95) owns those, on top of these raw values.

KAN-95: `apply_pre_rank_guards`/`dedupe_candidates`/`apply_boundary_nudge` sequence the
pure guard functions in `domain/candidate.py` against real words/config -- still no I/O
of their own; `jobs/handlers.py` is the only caller that also holds a port (Media, for
scene-change snap).
"""

from __future__ import annotations

import dataclasses
import difflib
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from vidrezo.domain import candidate as candidate_domain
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


def rank_globally(candidates: Sequence[Any], *, candidate_count: int) -> list[Any]:
    """spec-mvp.md: "Chunks rank globally" -- the LLM only ranks within its own chunk's
    window, so the cross-chunk order is score, highest first, truncated to what was
    requested (D4/AC3: fewer than requested is returned as-is, never padded). Generic
    over anything with a `.score` (`MatchedCandidate` pre-KAN-95, `GuardedCandidate`
    since -- KAN-95's dedupe must run, and truncate, before the critic/pause/scene pass,
    so this is called on the guarded set now, never on raw matches)."""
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


# --- Guard chain orchestration (KAN-95) -------------------------------------------------


@dataclass(frozen=True)
class GuardedCandidate:
    """A `MatchedCandidate` plus the guard chain's own state: the boundaries guards have
    moved to so far, and the accumulated `guard_moves` provenance (jsonb shape,
    AC6) -- `candidate` itself (title/quotes/score/line indices/match ratios) never
    changes; only `start_seconds`/`end_seconds` do, guard by guard."""

    candidate: MatchedCandidate
    start_seconds: float
    end_seconds: float
    guard_moves: list[dict[str, Any]] = field(default_factory=list)

    @property
    def score(self) -> int:
        return self.candidate.score

    @property
    def chunk_index(self) -> int:
        return self.candidate.chunk_index


def apply_pre_rank_guards(
    candidates: Sequence[MatchedCandidate],
    *,
    words_by_chunk: dict[int, Sequence[Word]],
    pad_seconds: float,
    lo_seconds: float,
    hi_seconds: float,
    duration_clamp_retries: int,
    source_duration_seconds: float | None = None,
) -> list[GuardedCandidate]:
    """D6 order, first half: word snap -> duration clamp (dropping what still doesn't
    fit) -> overlap dedupe, across every chunk's Candidates together (D6: "dedupe over
    ALL chunks' Candidates") -- this must run, and drop what it drops, before
    `rank_globally` truncates, or the returned-count/shortfall accounting silently lies
    (KAN-95 brief S2). `source_duration_seconds` (review r3 nit) bounds the word-snap
    pad from above so it can never push a boundary past the Source Video's own probed
    length."""
    guarded: list[GuardedCandidate] = []
    for matched in candidates:
        words = words_by_chunk[matched.chunk_index]
        start, end, word_moves = candidate_domain.snap_to_word(
            matched.start_seconds,
            matched.end_seconds,
            words,
            pad_seconds=pad_seconds,
            source_duration_seconds=source_duration_seconds,
        )
        clamped = candidate_domain.clamp_duration(
            start,
            end,
            words,
            lo_seconds=lo_seconds,
            hi_seconds=hi_seconds,
            retries=duration_clamp_retries,
        )
        if clamped is None:
            continue  # spec-mvp.md :233 -- a guard drop is a normal success-path outcome
        final_start, final_end, clamp_moves = clamped
        moves = [m.as_provenance() for m in (*word_moves, *clamp_moves)]
        guarded.append(
            GuardedCandidate(
                candidate=matched,
                start_seconds=final_start,
                end_seconds=final_end,
                guard_moves=moves,
            )
        )
    return dedupe_candidates(guarded)


def dedupe_candidates(guarded: Sequence[GuardedCandidate]) -> list[GuardedCandidate]:
    """D4: any non-zero interval overlap loses to the higher score (ties: earlier
    start); this is also the seam-dedupe mechanism (spec-mvp.md :229) since a chunk seam
    duplicate is just another overlapping pair once chunk_index stops mattering to the
    comparison."""
    intervals = [
        candidate_domain.Interval(id=i, start=g.start_seconds, end=g.end_seconds, score=g.score)
        for i, g in enumerate(guarded)
    ]
    keep_ids = set(candidate_domain.dedupe_overlaps(intervals))
    return [g for i, g in enumerate(guarded) if i in keep_ids]


def apply_boundary_nudge(
    guarded: GuardedCandidate,
    guard_name: str,
    proposed_start: float,
    proposed_end: float,
    *,
    words: Sequence[Word],
    lo_seconds: float,
    hi_seconds: float,
    other_spans: Sequence[tuple[float, float]],
    always_record: bool = False,
    extra_by_boundary: dict[str, dict[str, Any]] | None = None,
) -> GuardedCandidate:
    """D6, second half (D9 repair): a post-truncation nudge (critic/pause/scene) is
    re-checked for word safety (`enforce_word_safety` -- AC1 must hold for every
    persisted Candidate, not just after guard 1; no padding added here, or it would
    accumulate across every later guard that re-checks a boundary it didn't itself
    move), then checked against the duration window and against every OTHER
    Candidate's CURRENT span in `other_spans` -- whether that Candidate has already
    been fully processed (higher score) or hasn't been touched yet (lower score, still
    at its pre-nudge guarded span) -- break either invariant and the whole nudge is
    reverted, recorded as reverted in `guard_moves` (D6/D9) for every guard, not only
    scene, even when the proposal itself was a no-op (nothing moved, but keeping the
    Candidate where it is would violate the window/overlap invariant): AC3 must hold
    for every persisted Candidate, not only for whichever one's own nudge happened to
    be the one that moved. `always_record`/`extra_by_boundary` exist for scene-snap
    only: CPU cost is measured whether or not the boundary actually moved (KAN-95 brief
    S3), so that guard writes a provenance entry every time, carrying `cpu_s` -- keyed
    per boundary (`{"start": {...}, "end": {...}}`), since each boundary's own window
    is a separate detector call with its own separate cost; a single shared value
    would double-count when summed per Candidate."""
    resnap_start, resnap_end, resnap_moves = candidate_domain.enforce_word_safety(
        proposed_start, proposed_end, words
    )
    duration_ok = lo_seconds <= (resnap_end - resnap_start) <= hi_seconds
    overlap_ok = not any(
        resnap_start < o_end and o_start < resnap_end for o_start, o_end in other_spans
    )
    accept = duration_ok and overlap_ok

    new_moves = list(guarded.guard_moves)
    for boundary, before, after in (
        ("start", guarded.start_seconds, proposed_start),
        ("end", guarded.end_seconds, proposed_end),
    ):
        # A no-op proposal (before == after) is worth recording too when it's being
        # reverted: the Candidate is being kept exactly where it already violates the
        # window/overlap invariant (e.g. a higher-score neighbour's own nudge just
        # extended into it), and that needs a `reverted: true` trace even though this
        # guard itself never moved anything (D9).
        if before == after and accept and not always_record:
            continue
        extra = (extra_by_boundary or {}).get(boundary, {})
        move = candidate_domain.GuardMove(
            guard_name, boundary, before, after, reverted=not accept, extra=extra
        )
        new_moves.append(move.as_provenance())
    if accept:
        new_moves.extend(m.as_provenance() for m in resnap_moves)

    return dataclasses.replace(
        guarded,
        start_seconds=resnap_start if accept else guarded.start_seconds,
        end_seconds=resnap_end if accept else guarded.end_seconds,
        guard_moves=new_moves,
    )


def summarize_guard_moves(guard_moves: Sequence[dict[str, Any]]) -> str:
    """Persisted `snap` column, KAN-95: a compact "<start>/<end>" summary of which
    guards actually moved each boundary (a reverted attempt is suffixed `~`) --
    replaces the pre-guard-chain "quote/quote" match-provenance string that column
    held in KAN-94 (match_start_ratio/match_end_ratio, not this column, are where that
    provenance still lives). A guard that ran but recorded a zero-delta measurement
    entry (scene-snap, always recorded for its CPU cost) is not "moved", so it is
    left out here."""
    by_boundary: dict[str, list[str]] = {"start": [], "end": []}
    for move in guard_moves:
        if move.get("delta_s", 0) == 0:
            continue
        tag = move["guard"] + ("~" if move.get("reverted") else "")
        bucket = by_boundary[move["boundary"]]
        if tag not in bucket:
            bucket.append(tag)
    return f"{'+'.join(by_boundary['start']) or 'none'}/{'+'.join(by_boundary['end']) or 'none'}"
