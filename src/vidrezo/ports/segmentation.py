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

import dataclasses
import json
import math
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
    vendor_cost_microcents: int = 0


@dataclass(frozen=True)
class CritiqueResult:
    start_idx: int
    end_idx: int
    start_quote: str
    end_quote: str
    vendor_cost_microcents: int = 0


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


class MalformedSegmentationResponse(Exception):
    """D13 (review-repair 1): raised by `OpenRouterSegmentation.segment()`/`critique()`,
    and only by them, when the vendor's response doesn't parse into the expected content
    shape -- not valid JSON, a candidate missing/wrong-typed schema keys, or an HTTP 200
    with no usable `choices` (OpenRouter can return a 2xx with an empty/missing
    `choices` list on a content-moderation or provider-routing failure -- an `IndexError`
    that the old broad stdlib-exception tuple this replaces did not cover). Converted at
    this adapter boundary, not caught anywhere near engine/matching code, so the
    handler's per-chunk re-ask (`jobs/handlers.py::_segment_analysis`) classifies by
    exception identity, not by reused stdlib exception types anything could raise.
    Distinct from a transport/HTTP-status error (a non-2xx response, a connection
    error), which still propagates unclassified and fails the whole Job attempt.

    KAN-123: a malformed 200 was still billed -- `vendor_cost_microcents` carries what
    the call cost when the body was readable enough to say."""

    vendor_cost_microcents: int = 0


def reasoning_tokens_for(
    *, table: dict[str, dict[str, int]], model: str
) -> tuple[int, int, int, int]:
    """(generator_reasoning_tokens, critic_reasoning_tokens, generator_max_tokens,
    critic_max_tokens) for `model`, or `MissingReasoningTokens`. The output-token caps
    sit in the same per-model table entry as the reasoning caps (D13 fix 4: "a top-level
    max_tokens output cap per model alongside the reasoning cap")."""
    if model not in table:
        raise MissingReasoningTokens(model)
    entry = table[model]
    return (
        int(entry["generator"]),
        int(entry["critic"]),
        int(entry["generator_max_tokens"]),
        int(entry["critic_max_tokens"]),
    )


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

# Product prompt: the generator instructions this adapter sends to the vendor LLM
# (OpenRouter) with the transcript; filled in by `str.format`.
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

# Product prompt: the optional critic pass this adapter sends to the vendor LLM, one
# Candidate at a time (critic off by default, ADR 0003).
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


# D13 fix 1: what a shape failure anywhere in these two parse functions gets converted
# to at this boundary, so nothing downstream ever sees a raw stdlib exception type that
# unrelated engine code could also happen to raise.
_CONTENT_SHAPE_ERRORS = (json.JSONDecodeError, KeyError, TypeError, ValueError)


def _parse_segmentation_content(
    content: str, *, title_max_len: int, reason_max_len: int
) -> SegmentationResult:
    try:
        parsed = json.loads(content)
        return SegmentationResult(
            candidates=[
                RawCandidate(
                    start_idx=int(item["start_idx"]),
                    end_idx=int(item["end_idx"]),
                    title=str(item["title"])[:title_max_len],
                    start_quote=str(item["start_quote"]),
                    end_quote=str(item["end_quote"]),
                    reason=str(item["reason"])[:reason_max_len],
                    # D13 fix 2: clamp at the parse boundary so a model that drifts
                    # outside 0-100 can never trip the DB's `candidate_score_check` and
                    # abort the whole insert (spec-mvp.md :233 -- a Candidate this shape
                    # problem touches still succeeds, it just isn't scored honestly).
                    score=max(0, min(100, int(item["score"]))),
                )
                # AC8: `needs_context` is never read off `item` here -- dropped at this
                # parse boundary, so it cannot reach a RawCandidate, storage, or a
                # response.
                for item in parsed["candidates"]
            ]
        )
    except _CONTENT_SHAPE_ERRORS as error:
        raise MalformedSegmentationResponse(str(error)) from error


def _parse_critique_content(
    content: str, *, fallback_start: int, fallback_end: int
) -> CritiqueResult:
    try:
        parsed = json.loads(content)
        return CritiqueResult(
            start_idx=int(parsed.get("start_idx", fallback_start)),
            end_idx=int(parsed.get("end_idx", fallback_end)),
            start_quote=str(parsed.get("start_quote", "")),
            end_quote=str(parsed.get("end_quote", "")),
        )
    except _CONTENT_SHAPE_ERRORS as error:
        raise MalformedSegmentationResponse(str(error)) from error


def _extract_content(body: dict) -> str:
    """The one place `choices[0].message.content` is dug out of a raw OpenRouter
    response body -- an HTTP 200 with an empty/missing `choices` list (a real,
    documented OpenRouter behaviour on content-moderation or provider-routing failures,
    not hypothetical) raises `IndexError`/`KeyError` here, which the old
    `MALFORMED_RESPONSE_ERRORS` stdlib tuple this replaces did not cover -- it is
    converted to `MalformedSegmentationResponse` at this same boundary as every other
    content-shape failure."""
    try:
        return body["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as error:
        raise MalformedSegmentationResponse(f"no usable choice in response: {error}") from error


def _cost_microcents(body: object) -> int:
    """OpenRouter reports `usage.cost` in credits (1 credit = $1) on every response;
    $1 = 1,000,000 microcents. Absent, non-numeric or non-finite reads as 0."""
    usage = body.get("usage") if isinstance(body, dict) else None
    cost = usage.get("cost") if isinstance(usage, dict) else None
    numeric = isinstance(cost, int | float) and not isinstance(cost, bool)
    if numeric and math.isfinite(cost) and cost > 0:
        return round(cost * 1_000_000)
    return 0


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
    # D13 fix 4: the top-level completion-token cap, alongside the reasoning cap, so a
    # response that spends its whole budget on reasoning comes back `finish_reason:
    # "length"` with a bounded bill instead of an unbounded one.
    generator_max_tokens: int
    critic_max_tokens: int
    temperature: float
    title_max_len: int
    reason_max_len: int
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
        content, cost = self._call(
            prompt,
            reasoning_tokens=self.generator_reasoning_tokens,
            max_tokens=self.generator_max_tokens,
        )
        try:
            result = _parse_segmentation_content(
                content, title_max_len=self.title_max_len, reason_max_len=self.reason_max_len
            )
        except MalformedSegmentationResponse as error:
            error.vendor_cost_microcents = cost
            raise
        return dataclasses.replace(result, vendor_cost_microcents=cost)

    def critique(
        self, *, lines: list[TranscriptLine], start_idx: int, end_idx: int, language: str
    ) -> CritiqueResult:
        prompt = CRITIC_PROMPT.format(
            language=_language_name(language),
            start_idx=start_idx,
            end_idx=end_idx,
            transcript=_render_lines(lines),
        )
        content, cost = self._call(
            prompt, reasoning_tokens=self.critic_reasoning_tokens, max_tokens=self.critic_max_tokens
        )
        try:
            result = _parse_critique_content(
                content, fallback_start=start_idx, fallback_end=end_idx
            )
        except MalformedSegmentationResponse as error:
            error.vendor_cost_microcents = cost
            raise
        return dataclasses.replace(result, vendor_cost_microcents=cost)

    def _call(self, prompt: str, *, reasoning_tokens: int, max_tokens: int) -> tuple[str, int]:
        """(content, vendor_cost_microcents)."""
        if not self.api_key:
            raise RuntimeError(f"{self.api_key_env} is not set")
        response = self.client.post(
            "/api/v1/chat/completions",
            json={
                "model": self.model,
                "temperature": self.temperature,
                "max_tokens": max_tokens,
                "response_format": {"type": "json_object"},
                # ADR 0003: reasoning tokens pinned explicitly per model, never left to
                # the vendor's own default.
                "reasoning": {"max_tokens": reasoning_tokens},
                "messages": [{"role": "user", "content": prompt}],
            },
            headers={"Authorization": f"Bearer {self.api_key}"},
        )
        response.raise_for_status()
        # Round-2 repair (r1 BLOCKER): the *outer* HTTP body decode -- a CDN error page,
        # a truncated response, any 200 whose body simply isn't JSON -- must convert to
        # MalformedSegmentationResponse exactly like `_extract_content`'s inner
        # `choices` lookup does, or it escapes the handler's
        # `except MalformedSegmentationResponse` unclassified and fails the whole Job
        # attempt (the same bug class as the empty-`choices` case, one call earlier).
        try:
            body = response.json()
        except json.JSONDecodeError as error:
            raise MalformedSegmentationResponse(f"response body was not JSON: {error}") from error
        cost = _cost_microcents(body)
        try:
            return _extract_content(body), cost
        except MalformedSegmentationResponse as error:
            error.vendor_cost_microcents = cost
            raise
