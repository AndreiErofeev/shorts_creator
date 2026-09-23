"""Segmentation: transcript window + params -> raw candidate proposals, optional critic
pass (spec-mvp.md Ports table). ADR 0003: DeepSeek V4 Flash as both generator and critic,
through OpenRouter, with reasoning tokens pinned explicitly per model. Model and critic
are config switches within the one vendor (OpenRouter) -- not a multi-vendor swap like
Transcription's three ASR vendors -- so this port stays one adapter, config-driven by a
plain model string and a per-model reasoning-token table, not a VendorProfile.

Schema and prompt structure are ported from the KAN-13 prototype
(`prototypes/engine-candidates/run.py`, branch `prototype/engine-candidates`).
`needs_context` is read off the response and discarded at the parse boundary below: it is
never part of `RawCandidate`, so nothing downstream can persist or act on it (AC8) --
"it answered nothing on clips the founder rated кого их?" (ADR 0003).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Protocol

import httpx


@dataclass(frozen=True)
class TranscriptLine:
    index: int
    start: float
    end: float
    text: str


@dataclass(frozen=True)
class RawCandidate:
    start_idx: int
    end_idx: int
    title: str
    start_quote: str
    end_quote: str
    reason: str
    score: int


@dataclass(frozen=True)
class SegmentationResult:
    candidates: list[RawCandidate]


@dataclass(frozen=True)
class CritiqueResult:
    start_idx: int
    end_idx: int
    start_quote: str
    end_quote: str


class Segmentation(Protocol):
    def segment(
        self,
        *,
        lines: list[TranscriptLine],
        language: str,
        lo_seconds: int,
        hi_seconds: int,
        candidate_count: int,
    ) -> SegmentationResult: ...

    def critique(
        self, *, lines: list[TranscriptLine], start_idx: int, end_idx: int, language: str
    ) -> CritiqueResult: ...


class MissingReasoningTokens(RuntimeError):
    """ADR 0003: "reasoning tokens are pinned explicitly per model" -- a model with no
    entry in `[server.segmentation.reasoning_tokens]` is a config/startup error, not a
    silent unbounded call (DeepSeek once spent 45k thinking tokens and 169s on one
    prototype run, discovered only after the fact)."""

    def __init__(self, model: str):
        self.model = model
        super().__init__(f"no pinned reasoning-token budget configured for model {model!r}")


# D11 (repair cycle 2, KAN-94): what `OpenRouterSegmentation.segment()`/`critique()`
# raise when a vendor response parses as JSON-with-the-wrong-shape or not-JSON-at-all
# -- a malformed *content* problem, distinct from a transport/vendor failure (a
# non-2xx status, a connection error). The engine/handler layer classifies on this
# tuple to decide "re-ask the chunk" (malformed) vs. "raise and fail the Job attempt"
# (everything else) -- see jobs/handlers.py `_segment_analysis`.
MALFORMED_RESPONSE_ERRORS = (json.JSONDecodeError, KeyError, TypeError, ValueError)


def reasoning_tokens_for(*, table: dict[str, dict[str, int]], model: str) -> tuple[int, int]:
    """(generator_tokens, critic_tokens) for `model`, or `MissingReasoningTokens`."""
    if model not in table:
        raise MissingReasoningTokens(model)
    entry = table[model]
    return int(entry["generator"]), int(entry["critic"])


SCHEMA = {
    "candidates": [
        {
            "start_idx": "int, index of the first transcript line included",
            "end_idx": "int, index of the last transcript line included (inclusive)",
            "title": "short on-screen title in the video's language",
            "start_quote": "the first 5-8 words of the clip, verbatim from the transcript",
            "end_quote": "the last 5-8 words of the clip, verbatim from the transcript",
            "needs_context": (
                "what a viewer must already know to follow the first sentence; must be"
                " the word nothing"
            ),
            "reason": "one line, in the video's language: why this works as a standalone clip",
            "score": "0-100, how likely a viewer watches to the end and shares",
        }
    ]
}

# Coupled to PROMPT/CRITIC_PROMPT below -- bump both together, since the shipped prompt
# text is code, not config, but `analysis.prompt_version` (config-declared, D7) must
# still name whatever code actually ran.
PROMPT_VERSION = "v2"

PROMPT = """You are an editor picking short vertical clips from a long talking-head video. \
The video language is {language}.
The transcript below is numbered lines, each with [start-end] seconds. A clip is a \
contiguous range of lines, start_idx..end_idx inclusive, trimmed to exact words by \
start_quote and end_quote.

Rules:
- The THOUGHT sets the length, not a target: start where the topic is introduced and end \
where it is resolved. Duration must be between {lo} and {hi} seconds; prefer complete over \
short. Check the arithmetic.
- The first sentence must make sense to someone who has not seen the video. Never start \
with a continuation word (and, but, so, then, also, now, because, и, но, а, так что, вот, \
кстати, потому что) and never start in the middle of a topic: if the topic was set up \
earlier, move start_idx back to include the setup.
- End on a payoff: a conclusion, a verdict, a number, a punchline. Never end mid-argument \
or on a lead-in to the next point.
- Lines may not align with sentences and may lack punctuation. The clip must start at the \
first word of a sentence and end at the last word of a sentence; start_quote and end_quote \
pin those exact words inside start_idx and end_idx (they are used to trim the lines).
- Clips must not overlap. Return up to {n} clips, best first, spread across the video.
- Prefer moments with a strong claim, a surprising fact, a story, a joke or a concrete number.
- Write title and reason in {language}; quotes are copied verbatim.

Return ONLY JSON matching this schema (no prose):
{schema}

TRANSCRIPT:
{transcript}
"""

CRITIC_PROMPT = """You are reviewing one candidate short-video clip from a longer video, \
in isolation. The video language is {language}.
Below are the clip's own numbered transcript lines plus one line of context before and \
after, with the clip's current boundaries start_idx={start_idx}, end_idx={end_idx}.

Decide: does the opening make sense to someone who has not seen the video, and does the \
clip end on a payoff? If not, you may WIDEN start_idx earlier and/or end_idx later -- only \
as far as the lines given below. Never narrow either boundary.

Return ONLY JSON (no prose): {{"start_idx": int, "end_idx": int, \
"start_quote": "verbatim first 5-8 words", "end_quote": "verbatim last 5-8 words"}}

LINES:
{transcript}
"""


def _language_name(language: str) -> str:
    if language in ("ru", "en"):
        return {"ru": "Russian", "en": "English"}[language]
    return language or "the transcript's own language"


def _render_lines(lines: list[TranscriptLine]) -> str:
    return "\n".join(
        f"{line.index} [{line.start:.1f}-{line.end:.1f}] {line.text}" for line in lines
    )


def _parse_segmentation_content(content: str) -> SegmentationResult:
    parsed = json.loads(content)
    return SegmentationResult(
        candidates=[
            RawCandidate(
                start_idx=int(item["start_idx"]),
                end_idx=int(item["end_idx"]),
                title=str(item["title"]),
                start_quote=str(item["start_quote"]),
                end_quote=str(item["end_quote"]),
                reason=str(item["reason"]),
                score=int(item["score"]),
            )
            # AC8: `needs_context` is never read off `item` here -- dropped at this parse
            # boundary, so it cannot reach a RawCandidate, storage, or a response.
            for item in parsed["candidates"]
        ]
    )


def _parse_critique_content(
    content: str, *, fallback_start: int, fallback_end: int
) -> CritiqueResult:
    parsed = json.loads(content)
    return CritiqueResult(
        start_idx=int(parsed.get("start_idx", fallback_start)),
        end_idx=int(parsed.get("end_idx", fallback_end)),
        start_quote=str(parsed.get("start_quote", "")),
        end_quote=str(parsed.get("end_quote", "")),
    )


@dataclass(frozen=True)
class OpenRouterSegmentation:
    """The one real adapter (D7): OpenRouter is the only integration point, so unlike
    HttpTranscription there is no per-vendor profile -- just a model string and the two
    reasoning-token caps this model is pinned to. `client` is an `httpx.Client` already
    carrying `base_url` (workers/wiring.py builds it), mirroring HttpTranscription's
    shape: one POST per call, nothing else in this class ever builds a request.
    """

    model: str
    generator_reasoning_tokens: int
    critic_reasoning_tokens: int
    api_key_env: str
    api_key: str
    client: httpx.Client

    def segment(
        self,
        *,
        lines: list[TranscriptLine],
        language: str,
        lo_seconds: int,
        hi_seconds: int,
        candidate_count: int,
    ) -> SegmentationResult:
        prompt = PROMPT.format(
            language=_language_name(language),
            lo=lo_seconds,
            hi=hi_seconds,
            n=candidate_count,
            schema=json.dumps(SCHEMA, ensure_ascii=False, indent=1),
            transcript=_render_lines(lines),
        )
        content = self._call(prompt, reasoning_tokens=self.generator_reasoning_tokens)
        return _parse_segmentation_content(content)

    def critique(
        self, *, lines: list[TranscriptLine], start_idx: int, end_idx: int, language: str
    ) -> CritiqueResult:
        prompt = CRITIC_PROMPT.format(
            language=_language_name(language),
            start_idx=start_idx,
            end_idx=end_idx,
            transcript=_render_lines(lines),
        )
        content = self._call(prompt, reasoning_tokens=self.critic_reasoning_tokens)
        return _parse_critique_content(content, fallback_start=start_idx, fallback_end=end_idx)

    def _call(self, prompt: str, *, reasoning_tokens: int) -> str:
        if not self.api_key:
            raise RuntimeError(f"{self.api_key_env} is not set")
        response = self.client.post(
            "/api/v1/chat/completions",
            json={
                "model": self.model,
                "temperature": 0.2,
                "response_format": {"type": "json_object"},
                # ADR 0003: reasoning tokens pinned explicitly per model, never left to
                # the vendor's own default.
                "reasoning": {"max_tokens": reasoning_tokens},
                "messages": [{"role": "user", "content": prompt}],
            },
            headers={"Authorization": f"Bearer {self.api_key}"},
        )
        response.raise_for_status()
        body = response.json()
        return body["choices"][0]["message"]["content"]
