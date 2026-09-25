from __future__ import annotations

import hashlib
import math
from collections.abc import Sequence
from enum import StrEnum
from uuid import UUID

# ADR 0001 names "Analysis" as one of the three reference kinds a ledger entry can
# carry; mirrors INVITE_LINK_REFERENCE_TYPE (domain/invite_link.py).
ANALYSIS_REFERENCE_TYPE = "analysis"


class AnalysisState(StrEnum):
    """Confirmed-and-charged until the JobRunner settles it (KAN-96). Transcription
    progress is the Analysis Job's status and the `transcript` rows (KAN-93), not a state
    here. Do not add states nothing sets."""

    CONFIRMED = "confirmed"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class FailureReason(StrEnum):
    """Both refund. Only NO_CANDIDATES says anything about the source itself, so only it
    counts toward withdrawing the retry CTA (D-96b)."""

    NO_CANDIDATES = "no_candidates"
    ERROR = "error"


def zero_candidate_streak(outcomes: Sequence[tuple[str, str | None]]) -> int:
    """Consecutive zero-Candidate Analyses, newest first, from (state, failure_reason)
    pairs. A success ends the streak; an `error` failure or a still-running Analysis says
    nothing about the source and is skipped, not counted."""
    streak = 0
    for state, reason in outcomes:
        if state == AnalysisState.SUCCEEDED:
            break
        if state == AnalysisState.FAILED and reason == FailureReason.NO_CANDIDATES:
            streak += 1
    return streak


def quote_credits(*, source_seconds: float) -> int:
    """ADR 0001 / AC1: one Credit per started source minute — ceil(source minutes).
    KAN-121: quantised to milliseconds first, so float noise a few ULPs past a minute
    (frames / 29.97) is not a started minute; 60.5 s still costs 2."""
    return math.ceil(round(source_seconds, 3) / 60)


def clamp_seconds(value: int, *, absolute_lo: int, absolute_hi: int) -> int:
    """AC2: the backend takes lo/hi as parameters and clamps only to the absolute
    15s/300s bounds — never to a preset's own, narrower lo/hi. A request naming
    preset="short" but sending hi_seconds=290 keeps 290 (within the absolute range),
    it is not silently pulled back down to short's own hi of 60."""
    return max(absolute_lo, min(absolute_hi, value))


def offerable_candidate_counts(
    *, source_seconds: float, typical_clip_seconds: int, options: Sequence[int]
) -> list[int]:
    """AC3: an option is offered only when N <= source_seconds / typical_clip_seconds
    for the chosen preset — inclusive at the boundary, so a source video whose budget
    lands exactly on an offered count still gets it."""
    budget = source_seconds / typical_clip_seconds
    return [n for n in options if n <= budget]


def idempotency_key_for(
    *,
    source_video_id: UUID,
    preset: str,
    lo_seconds: int,
    hi_seconds: int,
    candidate_count: int,
) -> str:
    """D5: keyed on the full confirmed parameter set, not the Source Video alone —
    CONTEXT.md: "a Source Video may have several Analyses (retries)." A
    byte-identical double-submit collides on this key and charges once; a genuinely
    different confirmation (different preset/window/count) gets its own key, its own
    Analysis, its own Charge. Takes the already-clamped lo/hi so two raw requests that
    clamp to the same final window are treated as the same confirmation. SHA-256 over
    a plain colon-joined string, mirroring identity_key_for's hashing style
    (domain/invite_link.py) — reused as the Job's own idempotency_key
    (store.insert_job), not a new mechanism.
    """
    raw = f"{source_video_id}:{preset}:{lo_seconds}:{hi_seconds}:{candidate_count}"
    return hashlib.sha256(raw.encode()).hexdigest()


class InsufficientBalance(Exception):
    """AC6: the balance would not cover this Analysis's price. Carries the numbers
    the route turns into a structured, actionable refusal (D3) rather than a dead
    end — current balance, credits required, and the shortfall between them."""

    def __init__(self, *, balance: int, credits_required: int):
        self.balance = balance
        self.credits_required = credits_required
        self.shortfall = credits_required - balance
        super().__init__(
            f"balance {balance} is short {self.shortfall} Credits for a"
            f" {credits_required}-Credit Analysis"
        )
