"""ASR: audio + language hint -> word-timestamped transcript (spec-mvp.md Ports table).

D9 -- the ticket's own premise ("DeepInfra ... through its OpenAI-compatible endpoint",
"a Groq swap is base_url plus model-name") is wrong. DeepInfra serves whisper from a
NATIVE path (`/v1/inference/openai/whisper-large-v3`) whose multipart field is `audio`
(not `file`), whose prompt field is `initial_prompt` (not `prompt`), and whose word
objects are `{text,start,end}` (not `{word,start,end}`); DeepInfra's own blog states
audio is not on its OpenAI compatibility layer. Groq genuinely is OpenAI-shaped. So this
is ONE adapter and ONE Protocol, driven entirely by a config-sourced `VendorProfile` --
every field name, path and rate that differs between vendors lives in
defaults.toml's `[server.transcription.vendors.*]`, never in a branch here. Swapping the
active vendor is `active_vendor = "groq"` in config; tests/test_transcription.py proves
it (same adapter class, both profiles).

Both dialects normalise to one internal `Word` shape at this boundary -- nothing
downstream (the guard chain, KAN-94) ever learns which vendor ran.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from vidrezo.config import Config


@dataclass(frozen=True)
class Word:
    text: str
    start: float
    end: float


@dataclass(frozen=True)
class TranscriptionResult:
    words: list[Word]
    language: str
    vendor_cost_microcents: int
    # D5: "make which one was used observable" -- "vendor" when the vendor's own
    # response carried a cost figure, "config_rate" when this fell back to
    # rate_cents_per_hour x duration because it did not.
    cost_source: str


class Transcription(Protocol):
    def transcribe(
        self,
        *,
        audio: bytes,
        audio_duration_seconds: float,
        language_hint: str | None,
        prompt: str | None,
    ) -> TranscriptionResult: ...


# Batch/bulk surfaces (DeepInfra, Groq, OpenAI) — they keep audio on disk, outside Zero
# Data Retention. Groq's matters most: unlike OpenAI's, it accepts audio jobs.
BATCH_API_PATH_PREFIXES = (
    "/v1/openai/files",
    "/v1/openai/batches",
    "/openai/v1/batches",
    "/openai/v1/files",
    "/v1/batches",
    "/v1/files",
)


class BatchApiRefused(ValueError):
    pass


@dataclass(frozen=True)
class VendorProfile:
    """Every vendor-shape difference D9 identifies, as data. `extra_form_fields` covers
    the static per-vendor quirks that are neither the audio, the prompt nor the
    language (DeepInfra's `task=transcribe`; Groq's `response_format=verbose_json` and
    `timestamp_granularities[]=word`) -- still config, never a code branch.
    """

    base_url: str
    path: str
    model: str  # "" when the vendor takes no separate model field (DeepInfra: baked into path)
    api_key_env: str  # the env var name workers/wiring.py reads the key from; never the key
    audio_field: str
    prompt_field: str
    language_field: str
    extra_form_fields: dict[str, str]
    response_words_key: str
    response_word_text_key: str
    response_language_key: str
    response_duration_key: str
    response_cost_key: str  # "" when the vendor's response is not known to carry a cost figure
    rate_cents_per_hour: float
    # Shared, not per vendor: OpenAI-shaped verbose_json reports a language NAME
    # ("english"), DeepInfra an ISO 639-1 code. Both normalise to the code here.
    language_codes: dict[str, str]

    def __post_init__(self) -> None:
        """No profile, from config or built by hand, can point the adapter at Batch/bulk."""
        if "batch" in self.path.lower() or self.path.startswith(BATCH_API_PATH_PREFIXES):
            raise BatchApiRefused(f"{self.path} is a Batch/bulk API path")


def vendor_profile_from_config(config: Config, vendor: str) -> VendorProfile:
    raw = config.setting("transcription", "vendors", vendor)
    return VendorProfile(
        base_url=raw["base_url"],
        path=raw["path"],
        model=raw["model"],
        api_key_env=raw["api_key_env"],
        audio_field=raw["audio_field"],
        prompt_field=raw["prompt_field"],
        language_field=raw["language_field"],
        extra_form_fields=dict(raw.get("extra_form_fields", {})),
        response_words_key=raw["response_words_key"],
        response_word_text_key=raw["response_word_text_key"],
        response_language_key=raw["response_language_key"],
        response_duration_key=raw["response_duration_key"],
        response_cost_key=raw["response_cost_key"],
        rate_cents_per_hour=raw["rate_cents_per_hour"],
        language_codes=dict(config.setting("transcription", "language_codes")),
    )


def _language_code(profile: VendorProfile, reported: Any) -> str:
    """ISO 639-1, or "" when the vendor's value is neither a code nor a known name —
    "" is "not detected", never stored and never sent back as a hint."""
    if not isinstance(reported, str):
        return ""
    value = reported.strip().lower()
    if len(value) == 2 and value.isalpha():
        return value
    return profile.language_codes.get(value, "")


def _nested_get(body: dict[str, Any], dotted_key: str) -> Any | None:
    """DeepInfra nests its reported cost under `inference_status.cost`."""
    value: Any = body
    for part in dotted_key.split("."):
        if not isinstance(value, dict) or part not in value:
            return None
        value = value[part]
    return value


def _cost(profile: VendorProfile, body: dict[str, Any], duration_seconds: float) -> tuple[int, str]:
    if profile.response_cost_key:
        raw_cost_dollars = _nested_get(body, profile.response_cost_key)
        if isinstance(raw_cost_dollars, int | float):
            # $1 = 100 cents = 1,000,000 microcents (D5: cents x 10,000).
            return round(raw_cost_dollars * 1_000_000), "vendor"
    microcents = round(profile.rate_cents_per_hour * 10_000 * duration_seconds / 3600)
    return microcents, "config_rate"


@dataclass(frozen=True)
class HttpTranscription:
    """The one real adapter, config-driven per `VendorProfile`. `client` is an
    `httpx.Client` already carrying `base_url=profile.base_url` (workers/wiring.py
    builds it) -- `transcribe` issues exactly one POST, to `profile.path`, and nothing
    else in this class ever builds a request, so it structurally cannot reach a
    Batch/bulk endpoint no matter which vendor profile it is given.
    """

    profile: VendorProfile
    api_key: str
    client: httpx.Client

    def transcribe(
        self,
        *,
        audio: bytes,
        audio_duration_seconds: float,
        language_hint: str | None,
        prompt: str | None,
    ) -> TranscriptionResult:
        if not self.api_key:
            raise RuntimeError(f"{self.profile.api_key_env} is not set")
        data: dict[str, str] = dict(self.profile.extra_form_fields)
        if self.profile.model:
            data["model"] = self.profile.model
        if language_hint:
            data[self.profile.language_field] = language_hint
        if prompt and self.profile.prompt_field:
            data[self.profile.prompt_field] = prompt

        response = self.client.post(
            self.profile.path,
            data=data,
            files={self.profile.audio_field: ("chunk.mp3", audio, "audio/mpeg")},
            headers={"Authorization": f"Bearer {self.api_key}"},
        )
        response.raise_for_status()
        body = response.json()

        words = [
            Word(
                text=word[self.profile.response_word_text_key],
                start=word["start"],
                end=word["end"],
            )
            for word in body[self.profile.response_words_key]
        ]
        language = _language_code(self.profile, body.get(self.profile.response_language_key))
        # The vendor's own billed duration when it reports one (Groq bills a 10 s minimum),
        # else the length of the audio sent — never 0 for a chunk that was paid for.
        duration = body.get(self.profile.response_duration_key) or audio_duration_seconds
        vendor_cost_microcents, cost_source = _cost(self.profile, body, duration)
        return TranscriptionResult(
            words=words,
            language=language or (language_hint or ""),
            vendor_cost_microcents=vendor_cost_microcents,
            cost_source=cost_source,
        )
