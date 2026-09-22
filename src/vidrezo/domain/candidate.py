from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class CandidateState(StrEnum):
    """CONTEXT.md Candidate: "States: proposed, kept, rejected." KAN-94 only ever writes
    `proposed` -- Review (a later slice) is what transitions a Candidate."""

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
