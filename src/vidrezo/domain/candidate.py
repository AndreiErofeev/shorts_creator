from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from vidrezo.ports.transcription import Word


class CandidateState(StrEnum):
    """CONTEXT.md Candidate: "States: proposed, kept, rejected." Segmentation writes
    `proposed`; Keep/Skip on the review screen (KAN-98) moves it, either way and back."""

    PROPOSED = "proposed"
    KEPT = "kept"
    REJECTED = "rejected"


def tier_for(score: int, *, thresholds: dict[str, int]) -> str:
    """AC2: the tier is derived at read time from config thresholds -- never stored,
    and the score itself never crosses into a response the creator can reach.
    `thresholds` is `[server.segmentation.tier_thresholds]` (`best_min`/`strong_min`);
    anything under `strong_min` is "good"."""
    if score >= thresholds["best_min"]:
        return "best"
    if score >= thresholds["strong_min"]:
        return "strong"
    return "good"


@dataclass(frozen=True)
class CriticVerdict:
    """D3: extend-only, decided independently per boundary -- a proposal that narrows
    one side does not disqualify a genuine widening on the other. `as_provenance()` is
    the jsonb shape `candidate.critic_verdict` stores; spec-mvp.md lists "critic verdict
    if it ran" as required provenance, so a rejected narrowing is recorded, not silently
    dropped."""

    start_seconds: float
    end_seconds: float
    start_extended: bool
    end_extended: bool
    start_rejected: bool
    end_rejected: bool

    def as_provenance(self) -> dict[str, bool]:
        return {
            "start_extended": self.start_extended,
            "end_extended": self.end_extended,
            "start_rejected": self.start_rejected,
            "end_rejected": self.end_rejected,
        }


def apply_critic_extension(
    *, original_start: float, original_end: float, proposed_start: float, proposed_end: float
) -> CriticVerdict:
    """D3/ADR 0003: the critic "may only extend boundaries, never shrink them" -- enforced
    here, in domain code, never trusted from the LLM response verbatim. A proposal that
    moves `start` later or `end` earlier is ignored outright; the original boundary
    survives on that side."""
    start_rejected = proposed_start > original_start
    end_rejected = proposed_end < original_end
    start = original_start if start_rejected else proposed_start
    end = original_end if end_rejected else proposed_end
    return CriticVerdict(
        start_seconds=start,
        end_seconds=end,
        start_extended=start < original_start,
        end_extended=end > original_end,
        start_rejected=start_rejected,
        end_rejected=end_rejected,
    )


# --- Guard chain (KAN-95) ---------------------------------------------------------------
#
# Five guards, in build order: word snap -> duration clamp (one retry) -> overlap dedupe
# -> pause snap -> scene-change snap. Pure functions only -- no I/O, no port calls, no
# speaker/diarization logic (spec-mvp.md :225 -- "speaker-turn snap does not ship").
# `engine/segmentation.py` sequences these against real words/config; `jobs/handlers.py`
# is the only place that calls a port (Media.scene_cuts) and writes the result down.


@dataclass(frozen=True)
class GuardMove:
    """One `guard_moves` provenance entry -- AC6: "each guard writes which boundary it
    moved and by how much". `before`/`after` are the attempted values even when
    `reverted` -- D6: a post-truncation nudge (critic/pause/scene) that breaks the
    duration window or reintroduces an overlap is reverted, not silently dropped, so its
    attempt is still on the record."""

    guard: str
    boundary: str  # "start" | "end"
    before: float
    after: float
    reverted: bool = False
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def delta_s(self) -> float:
        return self.after - self.before

    def as_provenance(self) -> dict[str, Any]:
        entry: dict[str, Any] = {
            "guard": self.guard,
            "boundary": self.boundary,
            "before": round(self.before, 3),
            "after": round(self.after, 3),
            "delta_s": round(self.delta_s, 3),
        }
        if self.reverted:
            entry["reverted"] = True
        entry.update(self.extra)
        return entry


def _word_containing(t: float, words: Sequence[Word]) -> Word | None:
    for word in words:
        if word.start < t < word.end:
            return word
    return None


def _safe_start(t: float, words: Sequence[Word]) -> float:
    word = _word_containing(t, words)
    return word.start if word is not None else t


def _safe_end(t: float, words: Sequence[Word]) -> float:
    word = _word_containing(t, words)
    return word.end if word is not None else t


def snap_to_word(
    start: float,
    end: float,
    words: Sequence[Word],
    *,
    pad_seconds: float,
    source_duration_seconds: float | None = None,
) -> tuple[float, float, list[GuardMove]]:
    """D6 guard 1 (once, on the raw match): pad each boundary outward by `pad_seconds`
    (breathing room before/after the clip's own words), then re-snap -- if the pad
    itself pushed the boundary into a neighbouring word, extend further to that word's
    own edge rather than clipping into it. AC1: nothing crosses a word boundary, on the
    padded value or the unpadded one. See `enforce_word_safety` for the no-pad
    variant every later guard re-checks with -- padding must never accumulate across
    guards that merely re-verify a boundary they didn't move. `source_duration_seconds`
    (review r3 nit), when given, bounds the padded end target from above -- the start
    is already bounded below at 0.0 the same way -- before word-safety snapping is
    applied, not after: AC1 always wins over this defensive bound, so if the word
    containing the bounded target itself overruns the probed duration, the boundary
    still ends at that word's own edge rather than landing inside it."""
    moves: list[GuardMove] = []

    new_start = _safe_start(max(0.0, start - pad_seconds), words)
    if new_start != start:
        moves.append(GuardMove("word_snap", "start", start, new_start))

    end_target = end + pad_seconds
    if source_duration_seconds is not None:
        end_target = min(end_target, source_duration_seconds)
    new_end = _safe_end(end_target, words)
    if new_end != end:
        moves.append(GuardMove("word_snap", "end", end, new_end))

    return new_start, new_end, moves


def enforce_word_safety(
    start: float, end: float, words: Sequence[Word]
) -> tuple[float, float, list[GuardMove]]:
    """D6, every guard after word snap: a later nudge (duration clamp/critic/pause/
    scene) that happens to land back inside a word is pushed out to that word's own
    edge -- same direction convention as `snap_to_word` (start -> word.start, end ->
    word.end) -- but with no padding added, since the boundary already carries its
    pad from guard 1 and re-padding on every later guard would grow it without bound.
    A boundary that isn't inside a word passes through unchanged."""
    moves: list[GuardMove] = []

    new_start = _safe_start(start, words)
    if new_start != start:
        moves.append(GuardMove("word_snap", "start", start, new_start))

    new_end = _safe_end(end, words)
    if new_end != end:
        moves.append(GuardMove("word_snap", "end", end, new_end))

    return new_start, new_end, moves


def _nearest_word_end_at_or_after(t: float, words: Sequence[Word]) -> float | None:
    ends = [w.end for w in words if w.end >= t]
    return min(ends) if ends else None


def _nearest_word_end_at_or_before(t: float, words: Sequence[Word]) -> float | None:
    ends = [w.end for w in words if w.end <= t]
    return max(ends) if ends else None


def _nearest_word_start_at_or_before(t: float, words: Sequence[Word]) -> float | None:
    starts = [w.start for w in words if w.start <= t]
    return max(starts) if starts else None


def _nearest_word_start_at_or_after(t: float, words: Sequence[Word]) -> float | None:
    starts = [w.start for w in words if w.start >= t]
    return min(starts) if starts else None


def clamp_duration(
    start: float,
    end: float,
    words: Sequence[Word],
    *,
    lo_seconds: float,
    hi_seconds: float,
    retries: int,
) -> tuple[float, float, list[GuardMove]] | None:
    """D6 guard 2 / orchestrator decision D3: too short -> extend the END outward to the
    next word end that reaches `lo_seconds`; too long -> pull the END inward to the last
    word end within `hi_seconds`. One retry moves the START the other way instead (using
    only word data already in memory -- no fresh generator call). Still outside the
    window after the retry -> the Candidate is dropped (`None`): spec-mvp.md :233 makes
    a guard-dropped Candidate a normal success-path outcome, not a failure."""
    moves: list[GuardMove] = []
    cur_start, cur_end = start, end

    for attempt in range(retries + 1):
        duration = cur_end - cur_start
        if lo_seconds <= duration <= hi_seconds:
            return cur_start, cur_end, moves
        too_short = duration < lo_seconds
        move_end = attempt == 0  # attempt 0 moves the end; the retry moves the start

        if move_end:
            if too_short:
                candidate_end = _nearest_word_end_at_or_after(cur_start + lo_seconds, words)
            else:
                candidate_end = _nearest_word_end_at_or_before(cur_start + hi_seconds, words)
            if candidate_end is not None and candidate_end != cur_end and candidate_end > cur_start:
                moves.append(GuardMove("duration_clamp", "end", cur_end, candidate_end))
                cur_end = candidate_end
        else:
            if too_short:
                candidate_start = _nearest_word_start_at_or_before(cur_end - lo_seconds, words)
            else:
                candidate_start = _nearest_word_start_at_or_after(cur_end - hi_seconds, words)
            if (
                candidate_start is not None
                and candidate_start != cur_start
                and candidate_start < cur_end
            ):
                moves.append(GuardMove("duration_clamp", "start", cur_start, candidate_start))
                cur_start = candidate_start

    duration = cur_end - cur_start
    if lo_seconds <= duration <= hi_seconds:
        return cur_start, cur_end, moves
    return None


@dataclass(frozen=True)
class Interval:
    """One Candidate's span for the overlap-dedupe guard -- deliberately not
    `MatchedCandidate`/`GuardedCandidate` itself, so this stays a plain-data domain
    function (mirrors `apply_critic_extension`'s own floats-in shape)."""

    id: int
    start: float
    end: float
    score: int


def _overlaps(a: Interval, b: Interval) -> bool:
    return a.start < b.end and b.start < a.end


def dedupe_overlaps(intervals: Sequence[Interval]) -> list[int]:
    """D6 guard 3 / orchestrator decision D4: overlap is any non-zero intersection of
    [start, end) after padding; the higher score wins, ties broken by the earlier start.
    Compares every pair, across every chunk -- this is also the seam-dedupe mechanism
    (spec-mvp.md :229: "seam duplicates fall to the overlap guard"), since a chunk seam
    duplicate is just another overlapping pair once chunk_index stops mattering.
    Processing highest-score-first and only keeping an interval that clashes with
    nothing already kept realizes "higher score wins" transitively across every pair,
    not just adjacent ones. Returns the surviving ids, original order not preserved by
    the caller's responsibility."""
    kept: list[Interval] = []
    for item in sorted(intervals, key=lambda i: (-i.score, i.start)):
        if not any(_overlaps(item, k) for k in kept):
            kept.append(item)
    return [item.id for item in kept]


def _gaps(words: Sequence[Word], *, min_gap_seconds: float) -> list[tuple[float, float]]:
    return [
        (words[i].end, words[i + 1].start)
        for i in range(len(words) - 1)
        if words[i + 1].start - words[i].end >= min_gap_seconds
    ]


def _snap_boundary_to_pause(
    t: float,
    gaps: Sequence[tuple[float, float]],
    *,
    to_start_of_gap: bool,
    pad_seconds: float,
    max_shift_seconds: float,
) -> float:
    """A gap only qualifies if `t` already sits at or past its near edge -- since the
    computed target always lands within [gap_start, gap_end], that guarantees the
    whole move from `t` to the target stays inside the gap's own silence, never
    crossing real word content to get there. A gap whose *near* edge lies on the far
    side of `t` (a pause still ahead of/behind the clip's current span) is excluded
    outright, not just de-prioritized by distance -- otherwise the nearest-by-distance
    pick could land on a genuine in-clip pause (e.g. a mid-sentence breath) and
    silently eat real content from the front/back of the clip (review finding)."""
    best: float | None = None
    for gap_start, gap_end in gaps:
        if to_start_of_gap:
            if gap_end < t:
                continue  # gap lies entirely before t -- moving there eats content
            target = min(gap_end, gap_start + pad_seconds)
        else:
            if gap_start > t:
                continue  # gap lies entirely after t -- moving there eats content
            target = max(gap_start, gap_end - pad_seconds)
        distance = abs(target - t)
        if distance <= max_shift_seconds and (best is None or distance < abs(best - t)):
            best = target
    return best if best is not None else t


def snap_to_pause(
    start: float,
    end: float,
    words: Sequence[Word],
    *,
    min_gap_seconds: float,
    max_shift_seconds: float,
    pad_seconds: float,
) -> tuple[float, float, list[GuardMove]]:
    """D6 guard 4 / orchestrator decision D5: free from the gaps between ASR word
    timestamps only -- no `silencedetect` pass, no new dependency (ADR 0003). A boundary
    moves to the nearest inter-word gap >= `min_gap_seconds` within `max_shift_seconds`;
    the START lands at the gap's end minus pad (never before the gap starts), the END at
    the gap's start plus pad (never past the gap ends) -- so the clip keeps its pad
    breathing room without ever landing back inside a word on either side of the pause."""
    gaps = _gaps(words, min_gap_seconds=min_gap_seconds)
    moves: list[GuardMove] = []

    new_start = _snap_boundary_to_pause(
        start,
        gaps,
        to_start_of_gap=False,
        pad_seconds=pad_seconds,
        max_shift_seconds=max_shift_seconds,
    )
    if new_start != start:
        moves.append(GuardMove("pause_snap", "start", start, new_start))

    new_end = _snap_boundary_to_pause(
        end,
        gaps,
        to_start_of_gap=True,
        pad_seconds=pad_seconds,
        max_shift_seconds=max_shift_seconds,
    )
    if new_end != end:
        moves.append(GuardMove("pause_snap", "end", end, new_end))

    return new_start, new_end, moves


def snap_to_scene(t: float, cuts: Sequence[float]) -> float:
    """D6 guard 5 / orchestrator decision D7: the nearest detected scene cut within the
    window wins; no cut in the window (`cuts` empty -- the caller already restricted
    detection to +-`scene_snap_window_seconds`) leaves the boundary unchanged. Pure:
    takes the adapter's already-measured cut timestamps, never calls PySceneDetect
    itself (that lives on the `Media` port, engine/segmentation.py's orchestration)."""
    if not cuts:
        return t
    return min(cuts, key=lambda cut: abs(cut - t))
