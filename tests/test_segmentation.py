import copy
import dataclasses
import json
import shutil
import subprocess
from uuid import UUID

import httpx
import pytest

from tests.fakes import (
    FakeSegmentation,
    _fixture_raw_candidate,
    load_candidates,
    load_transcript,
)
from tests.test_transcription import _ready_source_video
from tests.test_transcription import analyze as _analyze
from vidrezo.api import store as api_store
from vidrezo.config import Config
from vidrezo.domain import candidate as candidate_domain
from vidrezo.domain.analysis import ANALYSIS_REFERENCE_TYPE
from vidrezo.domain.candidate import apply_critic_extension, tier_for
from vidrezo.domain.jobs import JobKind
from vidrezo.engine import segmentation as segmentation_engine
from vidrezo.jobs.runner import JobRunner
from vidrezo.ports.media import FfmpegMedia, SceneCutWindow
from vidrezo.ports.segmentation import (
    CritiqueResult,
    MalformedSegmentationResponse,
    MissingReasoningTokens,
    OpenRouterSegmentation,
    RawCandidate,
    SegmentationResult,
    TranscriptLine,
    _cost_microcents,
    reasoning_tokens_for,
)
from vidrezo.ports.transcription import Word
from vidrezo.workers.wiring import build_segmentation

FFMPEG_AVAILABLE = shutil.which("ffmpeg") is not None
try:
    import scenedetect  # noqa: F401

    SCENEDETECT_AVAILABLE = True
except ImportError:
    SCENEDETECT_AVAILABLE = False

FIFTY_FIVE_MINUTES = 55 * 60
# D13 fix 4: the engine module no longer hardcodes this -- it's
# server.segmentation.quote_match_threshold now -- but every engine-level test below
# passes the same value explicitly, so this stands in for it in assertions.
QUOTE_MATCH_THRESHOLD = 0.70

# Re-exposed under its own name: a plain `from tests.test_transcription import analyze`
# collides with every test below that also takes `analyze` as a parameter (ruff F811).
analyze = _analyze


def _confirm_with_count(client, source_video_id: str, *, candidate_count: int):
    body = {
        "preset": "standard",
        "lo_seconds": 30,
        "hi_seconds": 180,
        "candidate_count": candidate_count,
    }
    return client.post(f"/source-videos/{source_video_id}/analysis/confirm", json=body)


def _candidates(pool, analysis_id: UUID) -> list[api_store.CandidateRow]:
    with pool.connection() as conn:
        return api_store.candidates_for_analysis(conn, analysis_id=analysis_id)


def _with_segmentation_server(config: Config, **overrides) -> Config:
    server = copy.deepcopy(config.server)
    server["segmentation"].update(overrides)
    return Config(public=config.public, server=server)


def _with_transcription_server(config: Config, **overrides) -> Config:
    server = copy.deepcopy(config.server)
    server["transcription"].update(overrides)
    return Config(public=config.public, server=server)


def _drain_with(pool, ports, config: Config):
    return JobRunner(pool=pool, ports=ports, config=config).drain


def _analysis_job_statuses(pool, analysis_id: UUID) -> list[str]:
    with pool.connection() as conn:
        return [
            row[0]
            for row in conn.execute(
                "SELECT status FROM job WHERE kind = 'analysis' AND reference_id = %s"
                " ORDER BY queued_at",
                (analysis_id,),
            ).fetchall()
        ]


def _retry_via_new_job_attempt(pool, ports, *, analysis_id: UUID, source_video_id: str) -> None:
    """Mints a second Job for an already-processed Analysis and enqueues it -- the same
    two calls `confirm_analysis` itself makes once it decides a retry is warranted
    (api/routes/analysis.py:278-315: `store.insert_job` then `ports.queue.enqueue`),
    invoked directly instead of through that route's FAILED-only gate. `idempotency_key`
    omitted (`insert_job` only re-uses/increments an attempt when one is given) mints a
    genuinely new attempt-1 row every time, exactly like every non-Analysis Job kind
    already does. This is the nearest public boundary: it reaches the guard under test
    (`analysis.model is not None`, jobs/handlers.py) through a real `JobRunner.drain()`
    cycle, never by importing `_segment_analysis` or hand-building a `JobContext`."""
    with pool.connection() as conn:
        job_id = api_store.insert_job(
            conn,
            kind=JobKind.ANALYSIS,
            payload={"analysis_id": str(analysis_id), "source_video_id": str(source_video_id)},
            reference_type=ANALYSIS_REFERENCE_TYPE,
            reference_id=analysis_id,
            now=ports.clock.now(),
        )
        conn.commit()
    ports.queue.enqueue({"job_id": str(job_id), "kind": str(JobKind.ANALYSIS)})


def _spaced_candidate_words(
    count: int,
    *,
    words_per_segment: int = 12,
    word_span_seconds: float = 3.0,
    gap_seconds: float = 150.0,
) -> tuple[list[Word], list[tuple[int, str, str]]]:
    """KAN-95: `count` well-separated ~35s word segments, one `words_per_line=12` line
    each by construction, far enough apart that the guard chain's duration clamp/
    overlap dedupe never collides two tests' worth of genuinely distinct Candidates --
    unlike the shared 4-word default fixture, each segment alone already satisfies
    `clip_lo_seconds` (30s) with no clamp needed, so tests built on this stay focused on
    the behaviour they name (ranking, shortfall reporting, ...), not guard math. Returns
    the flat word list and, per segment, (line_index, start_quote, end_quote) -- the
    line index doubles as both `start_idx` and `end_idx` since one segment is exactly
    one line."""
    words: list[Word] = []
    quotes: list[tuple[int, str, str]] = []
    for segment in range(count):
        base = segment * (words_per_segment * word_span_seconds + gap_seconds)
        segment_words = [
            Word(
                text=f"seg{segment}tok{i}",
                start=base + i * word_span_seconds,
                end=base + i * word_span_seconds + word_span_seconds * 0.8,
            )
            for i in range(words_per_segment)
        ]
        words.extend(segment_words)
        quotes.append((segment, segment_words[0].text, segment_words[-1].text))
    return words, quotes


class TestCandidatePersistsFullProvenance:
    """AC1: both verbatim quotes, transcript line range, title, reason, score and full
    provenance (model, prompt version, critic verdict, guard_moves)."""

    def test_a_candidate_carries_everything_ac1_requires(
        self, analyze, drain, clean_database, config
    ):
        _source_video_id, analysis_id = analyze()

        drain()

        [row] = _candidates(clean_database, analysis_id)
        fixture = _fixture_raw_candidate()
        assert row.title == fixture.title
        assert row.reason == fixture.reason
        assert row.score == fixture.score
        assert row.start_quote == fixture.start_quote
        assert row.end_quote == fixture.end_quote
        assert (row.start_line_idx, row.end_line_idx) == (0, 0)
        # match_start_ratio/match_end_ratio/start_quote/end_quote above are still the
        # raw quote-to-word-timestamp match (D2, untouched by guards). start_seconds/
        # end_seconds are what the guard chain (KAN-95) actually persists: the raw
        # match (0.0, 1.4) is far short of clip_lo_seconds=30, so word snap pads the
        # end by 0.15s and duration clamp then extends it out to the fixture's own
        # trailing words until the window is satisfied.
        assert row.match_start_ratio == 1.0
        assert row.match_end_ratio == 1.0
        assert row.start_seconds == 0.0
        assert row.end_seconds == 31.0
        assert 30 <= row.end_seconds - row.start_seconds <= 180  # AC2, inside the window
        # KAN-95: `snap` is now a compact guard-move summary ("<start>/<end>"), not the
        # KAN-94 match-provenance string -- nothing moved the start, word_snap then
        # duration_clamp moved the end.
        assert row.snap == "none/word_snap+duration_clamp"
        assert row.state == "proposed"
        assert row.model == config.setting("segmentation", "active_model")
        assert row.prompt_version == config.setting("segmentation", "prompt_version")
        assert row.critic_verdict is None  # critic off by default (AC4)
        # AC6: every guard that moved a boundary (or, for scene-snap, ran at all --
        # its CPU cost is recorded even at zero delta) is on the record.
        guards_seen = [(m["guard"], m["boundary"], m["delta_s"]) for m in row.guard_moves]
        assert ("word_snap", "end", 0.15) in guards_seen
        assert ("duration_clamp", "end", 29.45) in guards_seen
        assert ("scene_snap", "start", 0.0) in guards_seen
        assert ("scene_snap", "end", 0.0) in guards_seen
        assert all("cpu_s" in m for m in row.guard_moves if m["guard"] == "scene_snap")

    def test_the_analysis_row_records_what_segmentation_actually_ran(
        self, analyze, drain, clean_database, config
    ):
        _source_video_id, analysis_id = analyze()

        drain()

        with clean_database.connection() as conn:
            row = api_store.get_analysis(conn, analysis_id=analysis_id)
        assert row.model == config.setting("segmentation", "active_model")
        assert row.prompt_version == config.setting("segmentation", "prompt_version")
        assert row.critic_enabled is False


class TestScoreNeverAppearsInAnyApiResponse:
    """AC2: the numeric score appears in no API response the creator can reach; only a
    tier derived at read time from config thresholds."""

    def test_the_candidates_route_never_serves_the_raw_score(self, analyze, client, drain):
        source_video_id, analysis_id = analyze()
        drain()

        response = client.get(f"/source-videos/{source_video_id}/analysis/{analysis_id}/candidates")

        assert response.status_code == 200
        assert '"score"' not in response.text
        # The tier label, not the number, is what's in the payload.
        body = response.json()
        [candidate] = body["candidates"]
        assert "score" not in candidate
        assert candidate["tier"] in {"best", "strong", "good"}

    def test_the_tier_matches_the_configured_thresholds(
        self, analyze, client, drain, segmentation, config
    ):
        thresholds = config.setting("segmentation", "tier_thresholds")
        best_score = thresholds["best_min"]
        segmentation.responses = [
            SegmentationResult(
                candidates=[
                    RawCandidate(
                        start_idx=0,
                        end_idx=0,
                        title="t",
                        start_quote="Привет и",
                        end_quote="добро пожаловать",
                        reason="r",
                        score=best_score,
                    )
                ]
            )
        ]
        source_video_id, analysis_id = analyze()

        drain()

        body = client.get(
            f"/source-videos/{source_video_id}/analysis/{analysis_id}/candidates"
        ).json()
        [candidate] = body["candidates"]
        assert candidate["tier"] == tier_for(best_score, thresholds=thresholds) == "best"

    def test_another_account_cannot_read_this_analysiss_candidates(
        self, analyze, second_client, make_account, sign_in_token, drain
    ):
        source_video_id, analysis_id = analyze()
        drain()
        make_account("other@example.com")
        second_client.post("/auth/session", json={"token": sign_in_token("other@example.com")})

        response = second_client.get(
            f"/source-videos/{source_video_id}/analysis/{analysis_id}/candidates"
        )

        assert response.status_code == 404


class TestCandidatesRouteRejectsASourceVideoAnalysisPairingMismatch:
    """The pairing check (`analysis.source_video_id != source_video_id`,
    api/routes/analysis.py) is a second, distinct guard from ownership of
    `source_video_id` itself: a caller who legitimately owns *some* Source Video must
    not be able to read a different one's Candidates just by pairing its own
    source_video_id with someone else's analysis_id. `test_another_account_cannot_read_
    this_analysiss_candidates` above never reaches this guard at all -- it 404s on
    ownership of `source_video_id` first, since the other account owns no Source Video."""

    def test_the_same_account_cannot_pair_it_with_a_different_source_video_of_its_own(
        self, analyze, client, blob_store, media, drain
    ):
        _source_video_id, analysis_id = analyze()
        drain()
        other_source_video_id = _ready_source_video(
            client, blob_store, media, drain, duration_seconds=600
        )

        response = client.get(
            f"/source-videos/{other_source_video_id}/analysis/{analysis_id}/candidates"
        )

        assert response.status_code == 404
        assert "candidates" not in response.json()

    def test_another_account_cannot_pair_its_own_source_video_with_this_analysis(
        self, analyze, second_client, make_account, sign_in_token, blob_store, media, drain
    ):
        _source_video_id, analysis_id = analyze()
        drain()
        make_account("other@example.com")
        second_client.post("/auth/session", json={"token": sign_in_token("other@example.com")})
        others_source_video_id = _ready_source_video(
            second_client, blob_store, media, drain, duration_seconds=600
        )

        response = second_client.get(
            f"/source-videos/{others_source_video_id}/analysis/{analysis_id}/candidates"
        )

        assert response.status_code == 404
        assert "candidates" not in response.json()


class TestFewerThanRequestedIsStatedNeverPadded:
    """AC3: returning fewer Candidates than requested is stated in the response, never
    padded."""

    def test_the_response_states_the_shortfall_and_does_not_pad(
        self, client, sign_in_as, grant_credits, blob_store, media, drain, segmentation, config
    ):
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _ready_source_video(
            client, blob_store, media, drain, duration_seconds=600
        )
        confirmed = _confirm_with_count(client, source_video_id, candidate_count=5)
        assert confirmed.status_code == 201
        analysis_id = confirmed.json()["analysis_id"]

        drain()

        body = client.get(
            f"/source-videos/{source_video_id}/analysis/{analysis_id}/candidates"
        ).json()
        assert body["requested_count"] == 5
        assert body["returned_count"] == 1  # the fixture generator returns exactly one
        assert len(body["candidates"]) == 1  # never padded to 5
        assert body["note"] == config.public["copy"]["analysis"][
            "candidates_shortfall_template"
        ].format(returned=1, requested=5)

    def test_no_shortfall_note_when_enough_are_returned(
        self,
        client,
        sign_in_as,
        grant_credits,
        blob_store,
        media,
        drain,
        segmentation,
        transcription,
    ):
        # KAN-95: 5 genuinely distinct, non-overlapping candidates -- 5 copies of the
        # same quote (the pre-guard-chain shape of this test) are now the same guard-
        # dropped-to-one Candidate the overlap-dedupe guard (D4) is supposed to enforce.
        words, quotes = _spaced_candidate_words(5)
        transcription.words = words
        segmentation.responses = [
            SegmentationResult(
                candidates=[
                    RawCandidate(
                        start_idx=line_idx,
                        end_idx=line_idx,
                        title=f"t{line_idx}",
                        start_quote=start_quote,
                        end_quote=end_quote,
                        reason="r",
                        score=50,
                    )
                    for line_idx, start_quote, end_quote in quotes
                ]
            )
        ]
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _ready_source_video(
            client, blob_store, media, drain, duration_seconds=600
        )
        confirmed = _confirm_with_count(client, source_video_id, candidate_count=5)
        analysis_id = confirmed.json()["analysis_id"]

        drain()

        body = client.get(
            f"/source-videos/{source_video_id}/analysis/{analysis_id}/candidates"
        ).json()
        assert (body["requested_count"], body["returned_count"]) == (5, 5)
        assert body["note"] is None


class TestZeroCandidatesStillSucceeds:
    """D4: zero Candidates persists none; the Analysis (and the Source Video) still
    succeed -- Refund-on-failure is KAN-96, not built here."""

    def test_zero_candidates_persists_none_and_the_source_video_still_becomes_ready(
        self, analyze, client, drain, clean_database, segmentation
    ):
        segmentation.responses = [SegmentationResult(candidates=[])]
        source_video_id, analysis_id = analyze()

        drain()

        assert _candidates(clean_database, analysis_id) == []
        assert client.get(f"/source-videos/{source_video_id}").json()["stage"] == "ready"
        body = client.get(
            f"/source-videos/{source_video_id}/analysis/{analysis_id}/candidates"
        ).json()
        assert (body["requested_count"], body["returned_count"]) == (10, 0)
        assert body["note"]


class TestCriticOffByDefaultAndExtendOnly:
    """AC4: the critic is off by default, one config switch, and may only extend
    boundaries -- never shrink them."""

    def test_off_by_default_no_critique_call_is_made(self, analyze, drain, segmentation):
        analyze()

        drain()

        assert segmentation.critique_calls == []

    def test_when_enabled_a_widened_boundary_is_kept_and_recorded(
        self, analyze, clean_database, ports, config, segmentation
    ):
        # Two lines (words_per_line=4) so the critic has somewhere to extend into.
        # KAN-95: trailing filler words beyond the quoted text give the duration-clamp
        # guard (D3) real runway to reach clip_lo_seconds (30s, the raw quoted span is
        # only 2s) -- the guard chain now runs ahead of the critic pass this test is
        # actually about, so the boundaries it hands the critic are the guard-adjusted
        # ones, not the raw quote match.
        words = [
            Word(text="Первое", start=0.0, end=0.5),
            Word(text="слово", start=0.5, end=1.0),
            Word(text="здесь", start=1.0, end=1.5),
            Word(text="тест", start=1.5, end=2.0),
            Word(text="Второе", start=2.0, end=2.5),
            Word(text="слово", start=2.5, end=3.0),
            Word(text="тоже", start=3.0, end=3.5),
            Word(text="тест", start=3.5, end=4.0),
        ] + [Word(text=f"filler{i}", start=5.0 + i * 2, end=5.0 + i * 2 + 1.0) for i in range(20)]
        ports.transcription.words = words
        segmentation.responses = [
            SegmentationResult(
                candidates=[
                    RawCandidate(
                        start_idx=1,
                        end_idx=1,
                        title="t",
                        start_quote="Второе слово",
                        end_quote="тоже тест",
                        reason="r",
                        score=90,
                    )
                ]
            )
        ]
        segmentation.critique_responses = [
            CritiqueResult(
                start_idx=0, end_idx=1, start_quote="Первое слово", end_quote="тоже тест"
            )
        ]
        custom_config = _with_segmentation_server(config, critic_enabled=True, words_per_line=4)

        _source_video_id, analysis_id = analyze()
        _drain_with(clean_database, ports, custom_config)()

        assert len(segmentation.critique_calls) == 1
        [row] = _candidates(clean_database, analysis_id)
        assert row.start_seconds == 0.0  # critic's widen, kept
        # KAN-95: the critic sees the guard-adjusted boundaries as "original" (D6) --
        # duration clamp already extended the end from the 4.0s raw match out past
        # 30s before the critic ever ran, so its own (now-narrower-by-comparison) end
        # proposal is rejected, not "unchanged".
        assert 30 <= row.end_seconds - row.start_seconds <= 180
        assert row.critic_verdict == {
            "start_extended": True,
            "end_extended": False,
            "start_rejected": False,
            "end_rejected": True,
        }
        guard_names = {m["guard"] for m in row.guard_moves}
        assert {"word_snap", "duration_clamp", "critic"} <= guard_names

    def test_a_narrowing_proposal_is_rejected_and_the_original_boundary_kept(self):
        """Engine-level: `critique_candidate` must not trust the LLM's proposal
        verbatim -- a proposal that pulls the end in earlier is ignored outright."""
        words = [
            Word(text="Alpha", start=0.0, end=1.0),
            Word(text="Beta", start=1.0, end=2.0),
            Word(text="Gamma", start=2.0, end=3.0),
            Word(text="Delta", start=3.0, end=4.0),
        ]
        original = segmentation_engine.MatchedCandidate(
            chunk_index=0,
            start_line_idx=0,
            end_line_idx=1,
            title="t",
            reason="r",
            score=50,
            start_quote="Alpha",
            end_quote="Delta",
            start_seconds=0.0,
            end_seconds=4.0,
            match_start_ratio=1.0,
            match_end_ratio=1.0,
            snap="quote/quote",
        )
        fake = FakeSegmentation(
            critique_responses=[
                CritiqueResult(start_idx=0, end_idx=0, start_quote="Alpha", end_quote="Beta")
            ]
        )

        verdict = segmentation_engine.critique_candidate(
            segmentation=fake,
            words=words,
            candidate=original,
            language="en",
            words_per_line=2,
            quote_match_threshold=0.70,
            title_max_len=200,
            reason_max_len=500,
        )

        assert verdict.end_rejected is True
        assert verdict.end_seconds == 4.0  # original kept, the narrowing is ignored
        assert verdict.start_rejected is False
        assert verdict.start_seconds == 0.0  # unchanged, not narrower either


class TestReasoningTokensPinnedPerModel:
    """AC5: reasoning tokens are pinned explicitly per model, for both generator and
    critic calls, never left to the vendor's own default."""

    def test_the_generator_call_carries_its_own_pinned_cap(self):
        seen: list[httpx.Request] = []
        body = {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {
                                "candidates": [
                                    {
                                        "start_idx": 0,
                                        "end_idx": 0,
                                        "title": "t",
                                        "start_quote": "a b",
                                        "end_quote": "c d",
                                        "needs_context": "nothing",
                                        "reason": "r",
                                        "score": 77,
                                    }
                                ]
                            }
                        )
                    }
                }
            ]
        }
        adapter = OpenRouterSegmentation(
            model="deepseek/deepseek-v4-flash",
            generator_reasoning_tokens=8000,
            critic_reasoning_tokens=2000,
            generator_max_tokens=12000,
            critic_max_tokens=4000,
            temperature=0.2,
            title_max_len=200,
            reason_max_len=500,
            api_key_env="VIDREZO_OPENROUTER_API_KEY",
            api_key="k",
            client=_recording_client("https://openrouter.ai", body, seen),
        )

        result = adapter.segment(
            lines=[TranscriptLine(0, 0.0, 1.0, "a b c d")],
            language="ru",
            lo_seconds=15,
            hi_seconds=60,
            candidate_count=5,
        )

        [request] = seen
        sent = json.loads(request.content)
        assert sent["model"] == "deepseek/deepseek-v4-flash"
        assert sent["reasoning"] == {"max_tokens": 8000}
        [candidate] = result.candidates
        assert candidate.score == 77
        assert not hasattr(candidate, "needs_context")  # AC8

    def test_the_critic_call_carries_its_own_smaller_cap(self):
        seen: list[httpx.Request] = []
        body = {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {"start_idx": 0, "end_idx": 1, "start_quote": "a", "end_quote": "d"}
                        )
                    }
                }
            ]
        }
        adapter = OpenRouterSegmentation(
            model="deepseek/deepseek-v4-flash",
            generator_reasoning_tokens=8000,
            critic_reasoning_tokens=2000,
            generator_max_tokens=12000,
            critic_max_tokens=4000,
            temperature=0.2,
            title_max_len=200,
            reason_max_len=500,
            api_key_env="VIDREZO_OPENROUTER_API_KEY",
            api_key="k",
            client=_recording_client("https://openrouter.ai", body, seen),
        )

        adapter.critique(
            lines=[TranscriptLine(0, 0.0, 1.0, "a b c d")],
            start_idx=0,
            end_idx=0,
            language="ru",
        )

        [request] = seen
        sent = json.loads(request.content)
        assert sent["reasoning"] == {"max_tokens": 2000}

    def test_a_missing_api_key_fails_the_call_instead_of_sending_it(self):
        seen: list[httpx.Request] = []
        adapter = OpenRouterSegmentation(
            model="deepseek/deepseek-v4-flash",
            generator_reasoning_tokens=8000,
            critic_reasoning_tokens=2000,
            generator_max_tokens=12000,
            critic_max_tokens=4000,
            temperature=0.2,
            title_max_len=200,
            reason_max_len=500,
            api_key_env="VIDREZO_OPENROUTER_API_KEY",
            api_key="",
            client=_recording_client("https://openrouter.ai", {}, seen),
        )

        with pytest.raises(RuntimeError, match="VIDREZO_OPENROUTER_API_KEY"):
            adapter.segment(
                lines=[TranscriptLine(0, 0.0, 1.0, "a")],
                language="ru",
                lo_seconds=15,
                hi_seconds=60,
                candidate_count=1,
            )
        assert seen == []

    def test_a_model_with_no_pinned_budget_is_a_config_startup_error(self, config):
        with pytest.raises(MissingReasoningTokens, match="unpinned/model"):
            reasoning_tokens_for(
                table=config.setting("segmentation", "reasoning_tokens"), model="unpinned/model"
            )

    def test_the_worker_refuses_to_build_the_adapter_for_an_unpinned_model(self, config):
        bad_config = _with_segmentation_server(config, active_model="unpinned/model")

        with pytest.raises(MissingReasoningTokens):
            build_segmentation(bad_config)


class TestOpenRouterReportsEachCallsCost:
    """KAN-123: OpenRouter's `usage.cost` (credits, 1 credit = $1) becomes the call's
    `vendor_cost_microcents`, on a malformed-but-billed response too."""

    def _adapter(self, body: dict) -> OpenRouterSegmentation:
        return OpenRouterSegmentation(
            model="deepseek/deepseek-v4-flash",
            generator_reasoning_tokens=8000,
            critic_reasoning_tokens=2000,
            generator_max_tokens=12000,
            critic_max_tokens=4000,
            temperature=0.2,
            title_max_len=200,
            reason_max_len=500,
            api_key_env="VIDREZO_OPENROUTER_API_KEY",
            api_key="k",
            client=_recording_client("https://openrouter.ai", body, []),
        )

    def _segment(self, adapter: OpenRouterSegmentation) -> SegmentationResult:
        return adapter.segment(
            lines=[TranscriptLine(0, 0.0, 1.0, "a b c d")],
            language="ru",
            lo_seconds=15,
            hi_seconds=60,
            candidate_count=1,
        )

    def test_a_generator_call_reports_its_usage_cost_in_microcents(self):
        body = {
            "choices": [{"message": {"content": json.dumps({"candidates": []})}}],
            "usage": {"prompt_tokens": 5000, "completion_tokens": 900, "cost": 0.00123},
        }

        assert self._segment(self._adapter(body)).vendor_cost_microcents == 1_230

    def test_a_critic_call_reports_its_usage_cost_in_microcents(self):
        content = json.dumps({"start_idx": 0, "end_idx": 0, "start_quote": "a", "end_quote": "d"})
        body = {"choices": [{"message": {"content": content}}], "usage": {"cost": 0.0004}}

        result = self._adapter(body).critique(
            lines=[TranscriptLine(0, 0.0, 1.0, "a b c d")], start_idx=0, end_idx=0, language="ru"
        )

        assert result.vendor_cost_microcents == 400

    @pytest.mark.parametrize("content", ["not json", json.dumps({"candidates": [{}]})])
    def test_a_malformed_response_still_carries_what_it_cost(self, content):
        body = {"choices": [{"message": {"content": content}}], "usage": {"cost": 0.002}}

        with pytest.raises(MalformedSegmentationResponse) as raised:
            self._segment(self._adapter(body))

        assert raised.value.vendor_cost_microcents == 2_000

    def test_empty_choices_still_carries_what_it_cost(self):
        with pytest.raises(MalformedSegmentationResponse) as raised:
            self._segment(self._adapter({"choices": [], "usage": {"cost": 0.001}}))

        assert raised.value.vendor_cost_microcents == 1_000

    @pytest.mark.parametrize("usage", [None, {}, {"cost": None}, {"cost": "0.1"}])
    def test_no_reported_cost_reads_as_zero(self, usage):
        body = {"choices": [{"message": {"content": json.dumps({"candidates": []})}}]}
        if usage is not None:
            body["usage"] = usage

        assert self._segment(self._adapter(body)).vendor_cost_microcents == 0

    @pytest.mark.parametrize("raw", ["Infinity", "NaN", "-1"])
    def test_a_non_finite_or_negative_cost_reads_as_zero(self, raw):
        """`json.loads` accepts `Infinity`/`NaN`; `round(inf)` would raise mid-attempt."""
        body = json.loads(f'{{"usage": {{"cost": {raw}}}}}')

        assert _cost_microcents(body) == 0


class TestTitlesAlwaysGenerated:
    """AC6: titles are always generated and stored, regardless of any Feature Flag --
    no invite-link Feature Flag gates Candidate creation."""

    def test_a_title_is_always_persisted_with_no_feature_flags_granted(
        self, analyze, drain, clean_database
    ):
        _source_video_id, analysis_id = analyze()

        drain()

        [row] = _candidates(clean_database, analysis_id)
        assert row.title  # non-empty, unconditionally


class TestChunkedSourcesRankGlobally:
    """AC7: Chunked sources rank globally across chunks -- the merge-and-sort happens
    after every chunk's Segmentation call, not per chunk."""

    def test_the_top_n_are_the_best_scores_across_every_chunk_not_per_chunk(
        self,
        client,
        sign_in_as,
        grant_credits,
        blob_store,
        media,
        drain,
        segmentation,
        transcription,
        clean_database,
    ):
        # KAN-95: 3 genuinely distinct, non-overlapping quotes per chunk -- reusing one
        # quote for all 3 scores (the pre-guard-chain shape of this test) made them
        # mutual duplicates the overlap-dedupe guard (D4) now correctly collapses to
        # one before this test's own ranking assertion ever runs.
        words, quotes = _spaced_candidate_words(3)
        transcription.words = words

        def _candidate(score: int, line_idx: int, start_quote: str, end_quote: str) -> RawCandidate:
            return RawCandidate(
                start_idx=line_idx,
                end_idx=line_idx,
                title=f"c{score}",
                start_quote=start_quote,
                end_quote=end_quote,
                reason="r",
                score=score,
            )

        segmentation.responses = [
            SegmentationResult(
                candidates=[
                    _candidate(95, *quotes[0]),
                    _candidate(85, *quotes[1]),
                    _candidate(10, *quotes[2]),
                ]
            ),
            SegmentationResult(
                candidates=[
                    _candidate(90, *quotes[0]),
                    _candidate(80, *quotes[1]),
                    _candidate(5, *quotes[2]),
                ]
            ),
        ]
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _ready_source_video(
            client, blob_store, media, drain, duration_seconds=FIFTY_FIVE_MINUTES
        )
        confirmed = _confirm_with_count(client, source_video_id, candidate_count=5)
        assert confirmed.status_code == 201
        analysis_id = confirmed.json()["analysis_id"]

        drain()

        rows = _candidates(clean_database, analysis_id)
        assert len(segmentation.calls) == 2  # one Segmentation call per chunk
        assert [row.score for row in rows] == [95, 90, 85, 80, 10]  # global, not per-chunk
        assert 5 not in [row.score for row in rows]  # the true bottom score is excluded
        assert {row.chunk_index for row in rows} == {0, 1}  # both chunks contributed


class TestSegmentationHeartbeatsExtendJobVisibility:
    """Repair cycle 1: a long segmentation phase (one Segmentation call per
    transcript chunk, potentially many critic calls) must not let the SQS message
    go visible again mid-Job -- mirrors the transcription loop's own per-chunk
    heartbeat (jobs/handlers.py's `_segment_analysis`)."""

    def test_a_heartbeat_is_sent_per_segmentation_call(
        self,
        client,
        sign_in_as,
        grant_credits,
        blob_store,
        media,
        drain,
        queue,
        transcription,
        segmentation,
    ):
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _ready_source_video(
            client, blob_store, media, drain, duration_seconds=FIFTY_FIVE_MINUTES
        )
        confirmed = _confirm_with_count(client, source_video_id, candidate_count=5)
        assert confirmed.status_code == 201
        before = len(queue.visibility_extensions)

        drain()

        assert len(segmentation.calls) == len(transcription.calls) > 0  # one per chunk
        # 1 (Job claim) + one per transcription chunk + one per segmentation chunk
        # (critic stays off by default here, so it adds none).
        assert len(queue.visibility_extensions) - before == (
            1 + len(transcription.calls) + len(segmentation.calls)
        )


class TestNeedsContextNeverPersistedOrUsed:
    """AC8: the generator's `needs_context` self-report is not persisted or used."""

    def test_raw_candidate_has_no_needs_context_field_at_all(self):
        candidate = RawCandidate(
            start_idx=0,
            end_idx=0,
            title="t",
            start_quote="a",
            end_quote="b",
            reason="r",
            score=50,
        )
        assert not hasattr(candidate, "needs_context")

    def test_it_is_absent_from_the_persisted_candidate_and_the_api_response(
        self, analyze, client, drain, clean_database
    ):
        source_video_id, analysis_id = analyze()

        drain()

        [row] = _candidates(clean_database, analysis_id)
        assert not hasattr(row, "needs_context")
        response = client.get(f"/source-videos/{source_video_id}/analysis/{analysis_id}/candidates")
        assert "needs_context" not in response.text


class TestQuoteMatchFallsBackToTheLineBoundary:
    """The match/snap provenance AC1 requires: a quote that does not match above
    threshold snaps to the line boundary instead, ratio recorded either way."""

    def test_a_non_matching_quote_snaps_to_the_line(self):
        words = [
            Word(text="Alpha", start=0.0, end=1.0),
            Word(text="Beta", start=1.0, end=2.0),
            Word(text="Gamma", start=2.0, end=3.0),
        ]
        fake = FakeSegmentation(
            responses=[
                SegmentationResult(
                    candidates=[
                        RawCandidate(
                            start_idx=0,
                            end_idx=0,
                            title="t",
                            start_quote="zzz not present anywhere",
                            end_quote="Gamma",
                            reason="r",
                            score=50,
                        )
                    ]
                )
            ]
        )

        [matched] = segmentation_engine.segment_chunk(
            segmentation=fake,
            words=words,
            language="en",
            lo_seconds=15,
            hi_seconds=60,
            candidate_count=5,
            words_per_line=12,
            chunk_index=0,
            quote_match_threshold=0.70,
            title_max_len=200,
            reason_max_len=500,
        )

        assert matched.snap == "line/quote"
        assert matched.start_seconds == 0.0  # the line's own start, not a quote match
        assert matched.match_start_ratio < 0.70


class TestDegenerateCandidatesAreDroppedNotCrashed:
    def test_a_candidate_whose_match_inverts_start_and_end_is_dropped(self):
        words = [Word(text="Alpha", start=0.0, end=1.0), Word(text="Beta", start=1.0, end=2.0)]
        fake = FakeSegmentation(
            responses=[
                SegmentationResult(
                    candidates=[
                        RawCandidate(
                            start_idx=0,
                            end_idx=0,
                            title="t",
                            start_quote="Beta",
                            end_quote="Alpha",
                            reason="r",
                            score=50,
                        )
                    ]
                )
            ]
        )

        matched = segmentation_engine.segment_chunk(
            segmentation=fake,
            words=words,
            language="en",
            lo_seconds=15,
            hi_seconds=60,
            candidate_count=5,
            words_per_line=12,
            chunk_index=0,
            quote_match_threshold=0.70,
            title_max_len=200,
            reason_max_len=500,
        )

        assert matched == []  # dropped, not persisted, and nothing raised


class TestOutOfRangeGeneratorIndicesAreClampedNotCrashed:
    """A generator response is free-form LLM output with no guarantee `start_idx`/
    `end_idx` fall inside the chunk's actual line count. `_match_candidate`
    (engine/segmentation.py) clamps both into `[0, len(lines) - 1]` and forces
    `end_line_idx >= start_line_idx`, so none of these ever reach an out-of-bounds
    `lines[...]` index or the DB's own `start_line_idx >= 0` / `end_line_idx >=
    start_line_idx` CHECK constraints (migrations/0015_candidate.sql). Three lines
    (words_per_line=2 over six words), so a valid index is 0..2."""

    @staticmethod
    def _six_words() -> list[Word]:
        return [Word(text=f"w{i}", start=float(i), end=float(i) + 0.9) for i in range(6)]

    def _matched(self, *, start_idx: int, end_idx: int) -> segmentation_engine.MatchedCandidate:
        fake = FakeSegmentation(
            responses=[
                SegmentationResult(
                    candidates=[
                        RawCandidate(
                            start_idx=start_idx,
                            end_idx=end_idx,
                            title="t",
                            start_quote="does not match anything",
                            end_quote="does not match anything either",
                            reason="r",
                            score=50,
                        )
                    ]
                )
            ]
        )
        [matched] = segmentation_engine.segment_chunk(
            segmentation=fake,
            words=self._six_words(),
            language="en",
            lo_seconds=15,
            hi_seconds=60,
            candidate_count=5,
            words_per_line=2,
            chunk_index=0,
            quote_match_threshold=0.70,
            title_max_len=200,
            reason_max_len=500,
        )
        return matched

    def test_negative_indices_clamp_to_the_first_line(self):
        matched = self._matched(start_idx=-5, end_idx=-3)

        assert (matched.start_line_idx, matched.end_line_idx) == (0, 0)
        assert matched.end_seconds > matched.start_seconds

    def test_indices_beyond_the_line_count_clamp_to_the_last_line(self):
        matched = self._matched(start_idx=999, end_idx=999_999)

        assert (matched.start_line_idx, matched.end_line_idx) == (2, 2)
        assert matched.end_seconds > matched.start_seconds

    def test_an_inverted_start_after_end_is_corrected_not_left_inverted(self):
        matched = self._matched(start_idx=2, end_idx=0)

        assert matched.start_line_idx == matched.end_line_idx == 2  # end pulled up to start
        assert matched.end_seconds > matched.start_seconds

    def test_extreme_indices_never_crash_the_attempt_end_to_end(
        self, analyze, drain, clean_database, segmentation
    ):
        segmentation.responses = [
            SegmentationResult(
                candidates=[
                    RawCandidate(
                        start_idx=-100,
                        end_idx=100_000,
                        title="t",
                        start_quote="zzz not present",
                        end_quote="zzz not present either",
                        reason="r",
                        score=50,
                    )
                ]
            )
        ]
        _source_video_id, analysis_id = analyze()

        drain()

        [row] = _candidates(clean_database, analysis_id)
        assert 0 <= row.start_line_idx <= row.end_line_idx
        assert row.end_seconds > row.start_seconds
        assert _analysis_job_statuses(clean_database, analysis_id)[-1] == "succeeded"


class TestCriticExtensionDomainFunction:
    """Pure unit tests of the extend-only rule itself (D3)."""

    def test_a_genuine_widening_on_both_sides_is_kept(self):
        verdict = apply_critic_extension(
            original_start=10.0, original_end=20.0, proposed_start=8.0, proposed_end=22.0
        )
        assert (verdict.start_seconds, verdict.end_seconds) == (8.0, 22.0)
        assert (verdict.start_extended, verdict.end_extended) == (True, True)
        assert (verdict.start_rejected, verdict.end_rejected) == (False, False)

    def test_a_narrowing_on_both_sides_is_fully_rejected(self):
        verdict = apply_critic_extension(
            original_start=10.0, original_end=20.0, proposed_start=12.0, proposed_end=18.0
        )
        assert (verdict.start_seconds, verdict.end_seconds) == (10.0, 20.0)
        assert (verdict.start_rejected, verdict.end_rejected) == (True, True)

    def test_a_mixed_proposal_extends_one_side_and_rejects_the_other(self):
        verdict = apply_critic_extension(
            original_start=10.0, original_end=20.0, proposed_start=5.0, proposed_end=18.0
        )
        assert (verdict.start_seconds, verdict.end_seconds) == (5.0, 20.0)
        assert (verdict.start_extended, verdict.end_rejected) == (True, True)


class TestTierDomainFunction:
    def test_boundaries_are_inclusive_at_the_minimum(self):
        thresholds = {"best_min": 80, "strong_min": 60}
        assert tier_for(80, thresholds=thresholds) == "best"
        assert tier_for(79, thresholds=thresholds) == "strong"
        assert tier_for(60, thresholds=thresholds) == "strong"
        assert tier_for(59, thresholds=thresholds) == "good"
        assert tier_for(0, thresholds=thresholds) == "good"


def _recording_client(base_url: str, body: dict, seen: list[httpx.Request]) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=body)

    return httpx.Client(base_url=base_url, transport=httpx.MockTransport(handler))


def _content_client(base_url: str, content: str) -> httpx.Client:
    """Like `_recording_client`, but returns a raw `choices[0].message.content` string
    the caller controls verbatim -- for probing what `OpenRouterSegmentation` does with
    a response that does not parse to the schema."""

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    return httpx.Client(base_url=base_url, transport=httpx.MockTransport(handler))


class TestTierIsDerivedAtReadTimeNotStored:
    """AC2, probed directly: retiering by changing config thresholds, with no data
    change and no Job re-run, must move the tier a persisted Candidate reports -- proof
    the tier is computed fresh on every read, never cached or written alongside the
    score."""

    def test_changing_thresholds_after_persisting_moves_the_tier_without_a_rerun(
        self, analyze, client, drain, config
    ):
        source_video_id, analysis_id = analyze()  # fixture Candidate score is 85
        drain()

        before = client.get(
            f"/source-videos/{source_video_id}/analysis/{analysis_id}/candidates"
        ).json()
        [candidate] = before["candidates"]
        assert candidate["tier"] == "best"  # 85 >= the default best_min (80)

        # Mutate the live config in place -- no Job runs again, no Candidate row changes.
        config.server["segmentation"]["tier_thresholds"]["best_min"] = 90

        after = client.get(
            f"/source-videos/{source_video_id}/analysis/{analysis_id}/candidates"
        ).json()
        [candidate_after] = after["candidates"]
        assert candidate_after["id"] == candidate["id"]  # same row
        assert candidate_after["tier"] == "strong"  # same score, 85 < the new best_min


class TestScoreAndSegmentationTunablesNeverLeakThroughConfig:
    """AC2, the other creator-reachable surface: `/config` is public and served raw
    (README/CLAUDE.md: every tunable lives in defaults.toml, `[server.*]` never crosses
    into `/config`). Neither the score nor any of the segmentation knobs that could be
    used to infer it belong there."""

    def test_config_never_serves_the_segmentation_server_section(self, client):
        body = client.get("/config").json()

        assert "segmentation" not in body
        text = client.get("/config").text
        assert '"score"' not in text
        assert "tier_thresholds" not in text
        assert "reasoning_tokens" not in text
        assert "active_model" not in text


class TestMalformedGeneratorResponseRaisesRatherThanSilentlyProducingNothing:
    """Probe: what does a generator response that does not parse to the schema do?
    `OpenRouterSegmentation.segment()` raises -- it does not swallow the error and
    return zero candidates for that chunk. (Whether that's the right behaviour for the
    *phase* as a whole is a separate question -- see
    TestSegmentationPhaseIsNotAllOrNothingOnPartialFailure below.)"""

    def test_content_that_is_not_json_raises(self):
        adapter = OpenRouterSegmentation(
            model="deepseek/deepseek-v4-flash",
            generator_reasoning_tokens=8000,
            critic_reasoning_tokens=2000,
            generator_max_tokens=12000,
            critic_max_tokens=4000,
            temperature=0.2,
            title_max_len=200,
            reason_max_len=500,
            api_key_env="VIDREZO_OPENROUTER_API_KEY",
            api_key="k",
            client=_content_client("https://openrouter.ai", "not json at all"),
        )

        with pytest.raises(MalformedSegmentationResponse):
            adapter.segment(
                lines=[TranscriptLine(0, 0.0, 1.0, "a")],
                language="ru",
                lo_seconds=15,
                hi_seconds=60,
                candidate_count=1,
            )

    def test_a_candidate_missing_a_required_schema_key_raises(self):
        content = json.dumps({"candidates": [{"start_idx": 0, "end_idx": 0}]})  # no title etc.
        adapter = OpenRouterSegmentation(
            model="deepseek/deepseek-v4-flash",
            generator_reasoning_tokens=8000,
            critic_reasoning_tokens=2000,
            generator_max_tokens=12000,
            critic_max_tokens=4000,
            temperature=0.2,
            title_max_len=200,
            reason_max_len=500,
            api_key_env="VIDREZO_OPENROUTER_API_KEY",
            api_key="k",
            client=_content_client("https://openrouter.ai", content),
        )

        with pytest.raises(MalformedSegmentationResponse):
            adapter.segment(
                lines=[TranscriptLine(0, 0.0, 1.0, "a")],
                language="ru",
                lo_seconds=15,
                hi_seconds=60,
                candidate_count=1,
            )


class TestEmptyChoicesIsClassifiedAsMalformed:
    """D13 fix 1 (review-repair 1): OpenRouter can return HTTP 200 with an empty or
    missing `choices` list (a real, documented behaviour on a content-moderation or
    provider-routing failure) -- this must classify as MalformedSegmentationResponse,
    the same as any other content-shape failure, not leak an unclassified IndexError
    that would fail the whole Job attempt and discard every other chunk's Candidates
    (spec-mvp.md :233)."""

    def test_an_empty_choices_list_raises_malformed_not_index_error(self):
        def handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"choices": []})

        adapter = OpenRouterSegmentation(
            model="deepseek/deepseek-v4-flash",
            generator_reasoning_tokens=8000,
            critic_reasoning_tokens=2000,
            generator_max_tokens=12000,
            critic_max_tokens=4000,
            temperature=0.2,
            title_max_len=200,
            reason_max_len=500,
            api_key_env="VIDREZO_OPENROUTER_API_KEY",
            api_key="k",
            client=httpx.Client(
                base_url="https://openrouter.ai", transport=httpx.MockTransport(handler)
            ),
        )

        with pytest.raises(MalformedSegmentationResponse):
            adapter.segment(
                lines=[TranscriptLine(0, 0.0, 1.0, "a")],
                language="ru",
                lo_seconds=15,
                hi_seconds=60,
                candidate_count=1,
            )

    def test_a_missing_choices_key_also_raises_malformed(self):
        def handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={})

        adapter = OpenRouterSegmentation(
            model="deepseek/deepseek-v4-flash",
            generator_reasoning_tokens=8000,
            critic_reasoning_tokens=2000,
            generator_max_tokens=12000,
            critic_max_tokens=4000,
            temperature=0.2,
            title_max_len=200,
            reason_max_len=500,
            api_key_env="VIDREZO_OPENROUTER_API_KEY",
            api_key="k",
            client=httpx.Client(
                base_url="https://openrouter.ai", transport=httpx.MockTransport(handler)
            ),
        )

        with pytest.raises(MalformedSegmentationResponse):
            adapter.critique(
                lines=[TranscriptLine(0, 0.0, 1.0, "a")], start_idx=0, end_idx=0, language="ru"
            )


class TestNonJsonHttpBodyIsClassifiedAsMalformed:
    """Round-2 repair (r1 BLOCKER): the outer HTTP response body -- not just the
    model's own `content` field inside it -- must classify as
    MalformedSegmentationResponse. OpenRouter, or anything in front of it (a CDN error
    page, a truncated response), can return HTTP 200 with a body that isn't JSON at
    all; `response.json()` must not leak a raw `json.JSONDecodeError` past the
    handler's per-chunk retry (spec-mvp.md :233)."""

    def _mock_adapter(self, body: bytes) -> OpenRouterSegmentation:
        def handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, content=body)

        return OpenRouterSegmentation(
            model="deepseek/deepseek-v4-flash",
            generator_reasoning_tokens=8000,
            critic_reasoning_tokens=2000,
            generator_max_tokens=12000,
            critic_max_tokens=4000,
            temperature=0.2,
            title_max_len=200,
            reason_max_len=500,
            api_key_env="VIDREZO_OPENROUTER_API_KEY",
            api_key="k",
            client=httpx.Client(
                base_url="https://openrouter.ai", transport=httpx.MockTransport(handler)
            ),
        )

    def test_a_non_json_response_body_raises_malformed_not_json_decode_error(self):
        adapter = self._mock_adapter(b"not json at all, an html error page maybe <html>")

        with pytest.raises(MalformedSegmentationResponse):
            adapter.segment(
                lines=[TranscriptLine(0, 0.0, 1.0, "a")],
                language="ru",
                lo_seconds=15,
                hi_seconds=60,
                candidate_count=1,
            )

    def test_a_non_json_response_body_also_raises_malformed_for_critique(self):
        adapter = self._mock_adapter(b"<html>502 bad gateway</html>")

        with pytest.raises(MalformedSegmentationResponse):
            adapter.critique(
                lines=[TranscriptLine(0, 0.0, 1.0, "a")], start_idx=0, end_idx=0, language="ru"
            )

    def test_a_chunk_with_a_non_json_body_is_retried_and_other_chunks_still_persist(
        self,
        client,
        sign_in_as,
        grant_credits,
        blob_store,
        media,
        drain,
        ports,
        config,
        clean_database,
    ):
        """Seam-level: swaps the real `OpenRouterSegmentation` in for
        `ports.segmentation` (ADR 0002 means the API app never calls this port at all,
        so this only changes what the worker-side drain below does) behind a transport
        that returns a non-JSON body for the first chunk's calls and a well-formed one
        for the second chunk's -- proving the fix holds through the real per-chunk
        retry loop in `_segment_analysis`, not just at the adapter's own boundary."""
        calls = 0

        def handler(_request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            if calls <= 2:  # chunk 1's initial attempt + its one malformed_retries retry
                return httpx.Response(200, content=b"not json")
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "candidates": [
                                            {
                                                "start_idx": 0,
                                                "end_idx": 0,
                                                "title": "t",
                                                "start_quote": "Привет и",
                                                "end_quote": "добро пожаловать",
                                                "reason": "r",
                                                "score": 80,
                                            }
                                        ]
                                    }
                                )
                            }
                        }
                    ]
                },
            )

        real_adapter = OpenRouterSegmentation(
            model="deepseek/deepseek-v4-flash",
            generator_reasoning_tokens=8000,
            critic_reasoning_tokens=2000,
            generator_max_tokens=12000,
            critic_max_tokens=4000,
            temperature=0.2,
            title_max_len=200,
            reason_max_len=500,
            api_key_env="VIDREZO_OPENROUTER_API_KEY",
            api_key="k",
            client=httpx.Client(
                base_url="https://openrouter.ai", transport=httpx.MockTransport(handler)
            ),
        )
        custom_ports = dataclasses.replace(ports, segmentation=real_adapter)
        segmentation_drain = _drain_with(clean_database, custom_ports, config)

        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _ready_source_video(
            client, blob_store, media, drain, duration_seconds=FIFTY_FIVE_MINUTES
        )
        confirmed = _confirm_with_count(client, source_video_id, candidate_count=5)
        assert confirmed.status_code == 201
        analysis_id = confirmed.json()["analysis_id"]

        segmentation_drain()

        rows = _candidates(clean_database, analysis_id)
        assert len(rows) == 1  # only chunk 2's candidate -- chunk 1 gave up after retrying
        assert rows[0].chunk_index == 1
        assert calls == 3  # chunk 1: 2 malformed calls, chunk 2: 1 well-formed call
        with clean_database.connection() as conn:
            [(status,)] = conn.execute(
                "SELECT status FROM job WHERE kind = 'analysis' ORDER BY attempt DESC LIMIT 1"
            ).fetchall()
        assert status == "succeeded"  # the whole attempt still succeeds (spec-mvp.md :233)


class TestScoreIsClampedAtTheParseBoundary:
    """D13 fix 2 (review-repair 1): a score outside 0-100 from the model (LLMs
    routinely drift outside an asked numeric range) is clamped at the same parse
    boundary that already validates types, so the DB's `candidate_score_check`
    constraint can never fail the whole insert loop over one bad candidate
    (spec-mvp.md :233 -- the phase still succeeds)."""

    def _adapter(self, score: int) -> OpenRouterSegmentation:
        content = json.dumps(
            {
                "candidates": [
                    {
                        "start_idx": 0,
                        "end_idx": 0,
                        "title": "t",
                        "start_quote": "a b",
                        "end_quote": "c d",
                        "reason": "r",
                        "score": score,
                    }
                ]
            }
        )
        return OpenRouterSegmentation(
            model="deepseek/deepseek-v4-flash",
            generator_reasoning_tokens=8000,
            critic_reasoning_tokens=2000,
            generator_max_tokens=12000,
            critic_max_tokens=4000,
            temperature=0.2,
            title_max_len=200,
            reason_max_len=500,
            api_key_env="VIDREZO_OPENROUTER_API_KEY",
            api_key="k",
            client=_content_client("https://openrouter.ai", content),
        )

    def test_a_score_above_100_is_clamped_to_100(self):
        result = self._adapter(150).segment(
            lines=[TranscriptLine(0, 0.0, 1.0, "a b c d")],
            language="en",
            lo_seconds=15,
            hi_seconds=60,
            candidate_count=1,
        )
        assert result.candidates[0].score == 100

    def test_a_negative_score_is_clamped_to_0(self):
        result = self._adapter(-5).segment(
            lines=[TranscriptLine(0, 0.0, 1.0, "a b c d")],
            language="en",
            lo_seconds=15,
            hi_seconds=60,
            candidate_count=1,
        )
        assert result.candidates[0].score == 0


class TestTitleAndReasonAreTruncatedAtTheParseBoundary:
    """D13 fix 4 (review-repair 1): title/reason are truncated at the parse boundary to
    server.segmentation.title_max_len/reason_max_len -- an adversarial or just verbose
    transcript (the transcript flows straight into the prompt) cannot drive an
    unbounded string into storage and every future GET candidates response."""

    def test_an_overlong_title_and_reason_are_truncated(self):
        content = json.dumps(
            {
                "candidates": [
                    {
                        "start_idx": 0,
                        "end_idx": 0,
                        "title": "t" * 300,
                        "start_quote": "a b",
                        "end_quote": "c d",
                        "reason": "r" * 700,
                        "score": 50,
                    }
                ]
            }
        )
        adapter = OpenRouterSegmentation(
            model="deepseek/deepseek-v4-flash",
            generator_reasoning_tokens=8000,
            critic_reasoning_tokens=2000,
            generator_max_tokens=12000,
            critic_max_tokens=4000,
            temperature=0.2,
            title_max_len=200,
            reason_max_len=500,
            api_key_env="VIDREZO_OPENROUTER_API_KEY",
            api_key="k",
            client=_content_client("https://openrouter.ai", content),
        )

        result = adapter.segment(
            lines=[TranscriptLine(0, 0.0, 1.0, "a b c d")],
            language="en",
            lo_seconds=15,
            hi_seconds=60,
            candidate_count=1,
        )

        assert len(result.candidates[0].title) == 200
        assert len(result.candidates[0].reason) == 500


class TestScoreAndLengthInvariantsEnforcedForAnySegmentationImplementation:
    """Round-2 repair (r2 MAJOR): score clamp and title/reason truncation must hold
    regardless of which Segmentation implementation produced the RawCandidate, not
    just OpenRouterSegmentation's own private parse. FakeSegmentation bypasses that
    parse entirely (it hands back RawCandidate objects directly), so a score/title/
    reason it returns unmodified proves the invariant is enforced in
    engine/segmentation.py's match_candidates -- the one place every implementation's
    output passes through -- rather than being an accidental property of one adapter."""

    def test_an_out_of_range_score_from_the_port_is_clamped_not_a_crashed_attempt(
        self, analyze, drain, clean_database, segmentation
    ):
        segmentation.responses = [
            SegmentationResult(
                candidates=[
                    RawCandidate(
                        start_idx=0,
                        end_idx=0,
                        title="t",
                        start_quote="Привет и",
                        end_quote="добро пожаловать",
                        reason="r",
                        score=150,
                    )
                ]
            )
        ]
        _source_video_id, analysis_id = analyze()

        drain()

        rows = _candidates(clean_database, analysis_id)
        assert len(rows) == 1  # persisted, not discarded by a candidate_score_check crash
        assert rows[0].score == 100
        with clean_database.connection() as conn:
            [(status,)] = conn.execute(
                "SELECT status FROM job WHERE kind = 'analysis' ORDER BY attempt DESC LIMIT 1"
            ).fetchall()
        assert status == "succeeded"

    def test_a_negative_score_from_the_port_is_clamped_to_zero(
        self, analyze, drain, clean_database, segmentation
    ):
        segmentation.responses = [
            SegmentationResult(
                candidates=[
                    RawCandidate(
                        start_idx=0,
                        end_idx=0,
                        title="t",
                        start_quote="Привет и",
                        end_quote="добро пожаловать",
                        reason="r",
                        score=-5,
                    )
                ]
            )
        ]
        _source_video_id, analysis_id = analyze()

        drain()

        [row] = _candidates(clean_database, analysis_id)
        assert row.score == 0

    def test_an_overlong_title_and_reason_from_the_port_are_truncated(
        self, analyze, drain, clean_database, segmentation, config
    ):
        title_max_len = config.setting("segmentation", "title_max_len")
        reason_max_len = config.setting("segmentation", "reason_max_len")
        segmentation.responses = [
            SegmentationResult(
                candidates=[
                    RawCandidate(
                        start_idx=0,
                        end_idx=0,
                        title="t" * 300,
                        start_quote="Привет и",
                        end_quote="добро пожаловать",
                        reason="r" * 700,
                        score=50,
                    )
                ]
            )
        ]
        _source_video_id, analysis_id = analyze()

        drain()

        [row] = _candidates(clean_database, analysis_id)
        assert len(row.title) == title_max_len
        assert len(row.reason) == reason_max_len


class TestSegmentationPhaseIsNotAllOrNothingOnPartialFailure:
    """D11 (repair cycle 2): spec-mvp.md :233 -- "An Analysis fails ... only when it
    ends with zero usable Candidates. A critic error, Candidates dropped by guards, or a
    retried malformed response all still succeed." `_segment_analysis` (jobs/handlers.py)
    now catches a critic error per Candidate (keeping the Candidate, recording the error
    in provenance) and retries a chunk's malformed generator response before giving that
    chunk up -- neither one discards a Candidate that never needed either."""

    def test_a_critic_error_on_one_candidate_does_not_discard_a_candidate_whose_critique_succeeded(
        self, analyze, clean_database, ports, config, segmentation
    ):
        # KAN-95: two genuinely distinct, non-overlapping candidates -- sharing one
        # quote (the pre-guard-chain shape of this test) made them mutual duplicates
        # the overlap-dedupe guard (D4) now collapses to one before critique ever runs.
        words, quotes = _spaced_candidate_words(2)
        ports.transcription.words = words
        segmentation.responses = [
            SegmentationResult(
                candidates=[
                    RawCandidate(
                        start_idx=quotes[0][0],
                        end_idx=quotes[0][0],
                        title="t1",
                        start_quote=quotes[0][1],
                        end_quote=quotes[0][2],
                        reason="r",
                        score=90,
                    ),
                    RawCandidate(
                        start_idx=quotes[1][0],
                        end_idx=quotes[1][0],
                        title="t2",
                        start_quote=quotes[1][1],
                        end_quote=quotes[1][2],
                        reason="r",
                        score=80,
                    ),
                ]
            )
        ]
        # Ranked by score, "t1" (90) is critiqued first and succeeds; "t2" (80) is
        # critiqued second and fails.
        segmentation.critique_fail_on_calls = {2}
        custom_config = _with_segmentation_server(config, critic_enabled=True)

        _source_video_id, analysis_id = analyze()
        _drain_with(clean_database, ports, custom_config)()

        rows = _candidates(clean_database, analysis_id)
        assert len(rows) == 2  # both survive; "t2" keeps its guard-adjusted boundaries
        by_title = {row.title: row for row in rows}
        assert by_title["t1"].critic_verdict["start_extended"] is False
        assert by_title["t2"].critic_verdict == {
            "error": True,
            "reason": "segmentation vendor returned malformed critique JSON",
        }
        # The generator's own (guard-adjusted, since the critique itself errored)
        # match is untouched by the failed critique -- no "critic" guard_moves entry.
        assert not any(m["guard"] == "critic" for m in by_title["t2"].guard_moves)

    def test_one_chunks_malformed_response_does_not_discard_another_chunks_candidates(
        self,
        client,
        sign_in_as,
        grant_credits,
        blob_store,
        media,
        drain,
        segmentation,
        clean_database,
    ):
        def _candidate(score: int) -> RawCandidate:
            return RawCandidate(
                start_idx=0,
                end_idx=0,
                title="t",
                start_quote="Привет и",
                end_quote="добро пожаловать",
                reason="r",
                score=score,
            )

        segmentation.responses = [
            SegmentationResult(candidates=[_candidate(90)]),
            SegmentationResult(candidates=[_candidate(80)]),
        ]
        # D11: a malformed response (not a transport error) for the second chunk -- it
        # is re-asked (server.segmentation.malformed_retries, default 1) and, still
        # malformed here, that chunk alone contributes zero Candidates.
        segmentation.malformed_on_calls = {2, 3}
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _ready_source_video(
            client, blob_store, media, drain, duration_seconds=FIFTY_FIVE_MINUTES
        )
        confirmed = _confirm_with_count(client, source_video_id, candidate_count=5)
        assert confirmed.status_code == 201
        analysis_id = confirmed.json()["analysis_id"]

        drain()

        rows = _candidates(clean_database, analysis_id)
        assert len(rows) == 1  # the first chunk's Candidate survived
        assert len(segmentation.calls) == 3  # chunk 1 (1 call) + chunk 2 (2, retried)


class TestATransportErrorFailsTheWholeAttemptWithNothingPersisted:
    """D11: unlike a malformed response, a transport/vendor error still raises and fails
    the whole Job attempt -- nothing is persisted (insertion only starts after every
    chunk and the global ranking finish), and the retry succeeds without duplicates."""

    def test_a_vendor_error_persists_nothing_and_the_retry_has_no_duplicates(
        self, analyze, client, drain, clean_database, segmentation
    ):
        segmentation.fail_on_calls = {1}
        source_video_id, analysis_id = analyze()

        drain()

        assert _candidates(clean_database, analysis_id) == []
        with clean_database.connection() as conn:
            [(status,)] = conn.execute(
                "SELECT status FROM job WHERE kind = 'analysis' ORDER BY attempt DESC LIMIT 1"
            ).fetchall()
        assert status == "failed"

        segmentation.fail_on_calls = set()
        confirmed_again = _confirm_with_count(client, source_video_id, candidate_count=10)
        assert confirmed_again.status_code == 201
        drain()

        # KAN-96: the retry is a new Analysis; the failed one keeps nothing.
        assert _candidates(clean_database, analysis_id) == []
        rows = _candidates(clean_database, UUID(confirmed_again.json()["analysis_id"]))
        assert len(rows) == 1  # exactly one, no duplicate from the failed first attempt


class TestSegmentationPhaseIsIdempotentOnRerun:
    """The guard (`analysis.model is not None`, jobs/handlers.py) proved through the real
    seam, not by importing `_segment_analysis` or hand-building a `JobContext`.

    `confirm_analysis` only mints a second Job attempt once the prior one is FAILED
    (api/routes/analysis.py:205-231), and `_segment_analysis`'s single closing
    `conn.commit()` (jobs/handlers.py, after `record_segmentation_params`) means a
    *completed* phase never ends its Job on an exception (KAN-96: zero Candidates still
    ends it FAILED, by the runner's rule, and re-confirming then opens a new Analysis).
    So cases (a)/(b) below, a completed phase's rerun, cannot be reached through
    `confirm` at all: `_retry_via_new_job_attempt` (`store.insert_job` + `queue.enqueue`,
    the same two calls `confirm_analysis` itself makes) is the nearest public boundary
    that still reaches the guard through a real `JobRunner.drain()` cycle. Case (c), a
    transport failure that genuinely leaves the prior attempt FAILED, *is* reachable
    through `confirm` and is exercised that way below.
    """

    def test_a_completed_run_with_candidates_is_not_rerun(
        self, analyze, drain, clean_database, ports
    ):
        source_video_id, analysis_id = analyze()
        drain()
        rows_before = _candidates(clean_database, analysis_id)
        assert len(rows_before) == 1
        calls_before = len(ports.segmentation.calls)
        with clean_database.connection() as conn:
            assert api_store.get_analysis(conn, analysis_id=analysis_id).model is not None

        _retry_via_new_job_attempt(
            clean_database, ports, analysis_id=analysis_id, source_video_id=source_video_id
        )
        drain()

        rows_after = _candidates(clean_database, analysis_id)
        assert [row.id for row in rows_after] == [row.id for row in rows_before]  # no dup
        assert len(ports.segmentation.calls) == calls_before  # no new vendor call at all
        assert _analysis_job_statuses(clean_database, analysis_id)[-1] == "succeeded"

    def test_a_completed_run_with_zero_candidates_is_not_rerun(
        self, analyze, drain, clean_database, ports, segmentation
    ):
        # D13 fix 3: the old guard (`candidates_for_analysis(...)`) was falsy on this
        # exact outcome and would have re-run the vendor here -- this is the case that
        # made the fix necessary.
        segmentation.responses = [SegmentationResult(candidates=[])]
        source_video_id, analysis_id = analyze()
        drain()
        assert _candidates(clean_database, analysis_id) == []
        calls_before = len(segmentation.calls)
        with clean_database.connection() as conn:
            assert api_store.get_analysis(conn, analysis_id=analysis_id).model is not None

        _retry_via_new_job_attempt(
            clean_database, ports, analysis_id=analysis_id, source_video_id=source_video_id
        )
        drain()

        assert _candidates(clean_database, analysis_id) == []  # still zero, not re-inserted
        assert len(segmentation.calls) == calls_before  # no new vendor call
        # KAN-96: zero usable Candidates is an Analysis failure, not a success.
        assert _analysis_job_statuses(clean_database, analysis_id)[-1] == "failed"

    def test_a_transport_failure_mid_phase_leaves_no_marker_and_the_retry_resegments(
        self, analyze, client, drain, clean_database, segmentation
    ):
        segmentation.fail_on_calls = {1}
        source_video_id, analysis_id = analyze()

        drain()

        assert _candidates(clean_database, analysis_id) == []
        with clean_database.connection() as conn:
            failed_analysis = api_store.get_analysis(conn, analysis_id=analysis_id)
        assert failed_analysis.model is None  # no marker -- nothing short-circuits a retry
        assert _analysis_job_statuses(clean_database, analysis_id)[-1] == "failed"

        segmentation.fail_on_calls = set()
        confirmed_again = _confirm_with_count(client, source_video_id, candidate_count=10)
        assert confirmed_again.status_code == 201  # FAILED is what confirm retries
        drain()

        retry_id = UUID(confirmed_again.json()["analysis_id"])  # KAN-96: a new Analysis
        rows = _candidates(clean_database, retry_id)
        assert len(rows) == 1  # the retry actually re-segmented, not silently skipped
        with clean_database.connection() as conn:
            assert api_store.get_analysis(conn, analysis_id=retry_id).model is not None


class TestRussianHyphenSplitQuoteMatching:
    """KAN-13 prototype's own motivating defect (kan94-brief.md, ported into
    `_find_quote`/`_norm`): Whisper RU has no punctuation and splits a hyphenated place
    name like "Саксония-Анхальт" across separate ASR word tokens, hyphen included as its
    own token -- but the LLM's verbatim quote still writes it as one hyphenated word. The
    fuzzy character-level match must still find it, not fall back to the line boundary.
    """

    def test_a_hyphenated_word_split_across_three_asr_tokens_still_matches_the_quote(self):
        words = [
            Word(text="в", start=0.0, end=0.2),
            Word(text="Саксония", start=0.2, end=0.9),
            Word(text="-", start=0.9, end=0.95),
            Word(text="Анхальт", start=0.95, end=1.6),
            Word(text="живут", start=1.6, end=2.0),
        ]
        fake = FakeSegmentation(
            responses=[
                SegmentationResult(
                    candidates=[
                        RawCandidate(
                            start_idx=0,
                            end_idx=0,
                            title="t",
                            start_quote="в Саксония-Анхальт",
                            end_quote="Саксония-Анхальт живут",
                            reason="r",
                            score=50,
                        )
                    ]
                )
            ]
        )

        [matched] = segmentation_engine.segment_chunk(
            segmentation=fake,
            words=words,
            language="ru",
            lo_seconds=15,
            hi_seconds=60,
            candidate_count=5,
            words_per_line=12,
            chunk_index=0,
            quote_match_threshold=0.70,
            title_max_len=200,
            reason_max_len=500,
        )

        assert matched.snap == "quote/quote"  # matched the quote, not a line fallback
        assert matched.match_start_ratio >= QUOTE_MATCH_THRESHOLD
        assert matched.match_end_ratio >= QUOTE_MATCH_THRESHOLD
        assert matched.start_seconds == 0.0  # "в" -- the true first word of the quote
        assert matched.end_seconds == 2.0  # "живут" -- the true last word of the quote


class TestCriticMixedExtendAndRejectEndToEnd:
    """AC4, end to end (not just the pure domain function): a single critic response
    that widens one boundary and narrows the other must, once persisted, show the widen
    kept and the narrowing rejected independently on each side."""

    def test_a_widen_on_one_side_and_a_narrow_on_the_other_are_decided_independently(
        self, analyze, clean_database, ports, config, segmentation
    ):
        # KAN-95: trailing filler beyond the quoted text gives the duration-clamp
        # guard (D3) real runway to reach clip_lo_seconds (30s) -- the raw quoted span
        # is only 2s, so without it the Candidate would be dropped before the critic
        # (this test's actual subject) ever ran.
        words = [
            Word(text="Первое", start=0.0, end=0.5),
            Word(text="слово", start=0.5, end=1.0),
            Word(text="здесь", start=1.0, end=1.5),
            Word(text="тест", start=1.5, end=2.0),
            Word(text="Второе", start=2.0, end=2.5),
            Word(text="слово", start=2.5, end=3.0),
            Word(text="тоже", start=3.0, end=3.5),
            Word(text="тест", start=3.5, end=4.0),
        ] + [Word(text=f"filler{i}", start=5.0 + i * 2, end=5.0 + i * 2 + 1.0) for i in range(20)]
        ports.transcription.words = words
        segmentation.responses = [
            SegmentationResult(
                candidates=[
                    RawCandidate(
                        start_idx=1,
                        end_idx=1,
                        title="t",
                        start_quote="Второе слово",
                        end_quote="тоже тест",
                        reason="r",
                        score=90,
                    )
                ]
            )
        ]
        # Widen start into line 0 (a genuine extension); narrow end back to line 1's own
        # start (a shrink) -- the two sides must be judged independently.
        segmentation.critique_responses = [
            CritiqueResult(
                start_idx=0, end_idx=1, start_quote="Первое слово", end_quote="Второе слово"
            )
        ]
        custom_config = _with_segmentation_server(config, critic_enabled=True, words_per_line=4)

        _source_video_id, analysis_id = analyze()
        _drain_with(clean_database, ports, custom_config)()

        [row] = _candidates(clean_database, analysis_id)
        assert row.start_seconds == 0.0  # extended earlier -- kept
        # KAN-95: the critic's narrower end proposal ("Второе слово") is rejected
        # against the guard-adjusted (already duration-clamped) end, not the 4.0s raw
        # match -- either way it's a narrowing, so end_rejected still holds.
        assert 30 <= row.end_seconds - row.start_seconds <= 180
        assert row.critic_verdict == {
            "start_extended": True,
            "end_extended": False,
            "start_rejected": False,
            "end_rejected": True,
        }


class TestCriticVerdictReflectsWhatWasActuallyAcceptedNotJustProposed:
    """Review r1 MAJOR: `critic_verdict` (jobs/handlers.py) used to be built from the
    critic's own proposal (`verdict.as_provenance()`) before `apply_boundary_nudge`
    decided whether to keep it -- so a legitimate extension (per the critic's own
    extend-only rule) that `apply_boundary_nudge` then reverted for colliding with
    another Candidate still claimed `end_extended: true`, actively misrepresenting
    what was actually persisted. Two candidates, word-snap/duration-clamp guarded (no
    clamp needed -- each raw quote already spans >= 15s, the "short" preset's own
    floor) to genuinely non-overlapping spans only ~1.7s apart: A (score 90, processed
    first) `[0.0, 20.15]`, B (score 80, not yet processed) `[21.85, 42.15]`. The critic
    legitimately proposes widening A's end into B's own line ("Alpha".."Echo" ->
    27.0s) -- a real extension (`end_extended` would be True on the critic's own
    terms) -- but `apply_boundary_nudge` correctly rejects it (D9: `other_spans`
    includes B's still-untouched span, and 27.0 lands inside it)."""

    def test_a_legitimately_extended_but_guard_reverted_boundary_is_not_claimed_as_extended(
        self,
        client,
        sign_in_as,
        grant_credits,
        blob_store,
        media,
        drain,
        ports,
        config,
        clean_database,
    ):
        words = [
            Word(text="Alpha", start=0.0, end=5.0),
            Word(text="Beta", start=5.0, end=10.0),
            Word(text="Gamma", start=10.0, end=15.0),
            Word(text="Delta", start=15.0, end=20.0),
            Word(text="Echo", start=22.0, end=27.0),
            Word(text="Foxtrot", start=27.0, end=32.0),
            Word(text="Golf", start=32.0, end=37.0),
            Word(text="Hotel", start=37.0, end=42.0),
        ]
        ports.transcription.words = words
        ports.segmentation.responses = [
            SegmentationResult(
                candidates=[
                    RawCandidate(
                        start_idx=0,
                        end_idx=0,
                        title="a",
                        start_quote="Alpha",
                        end_quote="Delta",
                        reason="r",
                        score=90,
                    ),
                    RawCandidate(
                        start_idx=1,
                        end_idx=1,
                        title="b",
                        start_quote="Echo",
                        end_quote="Hotel",
                        reason="r",
                        score=80,
                    ),
                ]
            )
        ]
        ports.segmentation.critique_responses = [
            # A's own critique: a genuine widen into B's line -- extend-only-legal on
            # the critic's own terms, but colliding with B's still-untouched span.
            CritiqueResult(start_idx=0, end_idx=1, start_quote="Alpha", end_quote="Echo"),
            # B's own critique: echoes its already-guarded span back -- both sides
            # narrower than the pad-extended guarded values, so both are rejected by
            # the critic's own extend-only rule; a clean no-op, not a second
            # collision.
            CritiqueResult(start_idx=1, end_idx=1, start_quote="Echo", end_quote="Hotel"),
        ]
        custom_config = _with_segmentation_server(config, critic_enabled=True, words_per_line=4)
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _ready_source_video(
            client, blob_store, media, drain, duration_seconds=600
        )
        confirmed = client.post(
            f"/source-videos/{source_video_id}/analysis/confirm",
            json={"preset": "short", "lo_seconds": 15, "hi_seconds": 60, "candidate_count": 5},
        )
        assert confirmed.status_code == 201
        analysis_id = confirmed.json()["analysis_id"]

        _drain_with(clean_database, ports, custom_config)()

        rows = {row.title: row for row in _candidates(clean_database, analysis_id)}
        assert set(rows) == {"a", "b"}
        a, b = rows["a"], rows["b"]

        # AC3: no overlap -- the collision is exactly what got the extension reverted.
        assert not (a.start_seconds < b.end_seconds and b.start_seconds < a.end_seconds)
        assert a.end_seconds == pytest.approx(20.15)  # the critic's extension to 27.0 did not land

        # The bug: before this fix, critic_verdict claimed end_extended=True here
        # regardless of the revert. Now it must not.
        assert a.critic_verdict == {
            "start_extended": False,
            "end_extended": False,
            "start_rejected": False,
            "end_rejected": False,
            "reverted": True,
        }
        [critic_end_move] = [
            m for m in a.guard_moves if m["guard"] == "critic" and m["boundary"] == "end"
        ]
        assert critic_end_move.get("reverted") is True

        # B's own critique is a clean no-op (both sides narrower than its own already
        # guarded span) -- not reverted, so no "reverted" key at all (only added when
        # true, same convention as GuardMove.as_provenance).
        assert b.critic_verdict == {
            "start_extended": False,
            "end_extended": False,
            "start_rejected": True,
            "end_rejected": True,
        }


# --- Guard chain (KAN-95) ---------------------------------------------------------------


class TestWordSnapDomainFunction:
    """D6 guard 1: 0.15s pad either side; a pad that lands inside a neighbouring word
    extends further to that word's own edge rather than clipping into it."""

    def test_pad_that_lands_inside_a_neighbouring_word_extends_to_its_edge(self):
        words = [Word("a", 0.0, 1.0), Word("b", 1.2, 2.0)]

        start, end, moves = candidate_domain.snap_to_word(1.1, 1.15, words, pad_seconds=0.15)

        assert start == 0.0  # 1.1-0.15=0.95 lands inside "a" -> "a".start
        assert end == 2.0  # 1.15+0.15=1.3 lands inside "b" -> "b".end
        assert {m.boundary for m in moves} == {"start", "end"}
        assert all(m.guard == "word_snap" for m in moves)

    def test_pad_with_room_just_adds_the_pad(self):
        words = [Word("a", 5.0, 6.0)]

        start, end, _moves = candidate_domain.snap_to_word(5.0, 6.0, words, pad_seconds=0.15)

        assert start == 4.85
        assert end == 6.15

    def test_start_pad_never_goes_negative(self):
        words = [Word("a", 0.0, 1.0)]

        start, _end, _moves = candidate_domain.snap_to_word(0.05, 1.0, words, pad_seconds=0.15)

        assert start == 0.0

    def test_end_pad_never_exceeds_source_duration_when_given(self):
        """Review r3 nit: the only guard whose padded value wasn't transitively bounded
        by real word/detector data -- the last word's own end plus the pad could land
        past the Source Video's own probed length. `source_duration_seconds` caps it."""
        words = [Word("a", 9.9, 10.0)]

        _start, end, moves = candidate_domain.snap_to_word(
            9.9, 10.0, words, pad_seconds=0.15, source_duration_seconds=10.0
        )

        assert end == 10.0  # 10.0+0.15=10.15 would overshoot -- clamped to the bound
        assert not any(m.boundary == "end" for m in moves)  # end never actually changed

    def test_end_pad_unbounded_when_source_duration_is_not_given(self):
        """Backward compatible: every pre-existing caller (the domain tests above, and
        any caller not passing the new kwarg) keeps the old, unbounded behaviour."""
        words = [Word("a", 9.9, 10.0)]

        _start, end, _moves = candidate_domain.snap_to_word(9.9, 10.0, words, pad_seconds=0.15)

        assert end == 10.15

    def test_word_safety_wins_over_the_duration_bound_when_the_containing_word_overruns_it(
        self,
    ):
        """Review r1 round-2 MAJOR: the old fix bounded `new_end` with a plain `min()`
        *after* `_safe_end` had already snapped it -- so when the padded target landed
        inside a word whose own end overran `source_duration_seconds`, the post-snap
        clamp pulled the boundary back inside that word (AC1 violation, with no
        guard_moves entry, since the pre/post clamp values happened to be equal). The
        fix bounds the pad TARGET first: `_safe_end` then sees the clamped target,
        finds it's inside the word, and extends to that word's own edge -- past the
        bound -- since AC1 always wins over this defensive one. Word `[9.9, 10.5]`,
        `source_duration_seconds=10.0`: the un-padded end (9.85) pads out to exactly
        10.0, which is inside the word."""
        words = [Word("a", 0.81, 9.85), Word("b", 9.9, 10.5)]

        _start, end, moves = candidate_domain.snap_to_word(
            0.0, 9.85, words, pad_seconds=0.15, source_duration_seconds=10.0
        )

        assert end == 10.5  # the word's own edge, not clamped inside it at 10.0
        assert not (9.9 < end < 10.5)  # AC1: never strictly inside the word
        end_moves = [m for m in moves if m.boundary == "end"]
        assert end_moves and end_moves[-1].after == end  # provenance agrees

    def test_a_zero_length_word_is_never_treated_as_containing_a_boundary(self):
        """Probe (e): a zero-duration word (`start == end`, a real ASR artifact) can
        never satisfy the strict `word.start < t < word.end` containment check --
        landing a boundary exactly on one is a safe no-op, never a crash or a snap to
        a degenerate [t, t) span."""
        words = [Word("glitch", 5.0, 5.0), Word("a", 5.0, 6.0)]

        start, end, moves = candidate_domain.snap_to_word(5.0, 5.0, words, pad_seconds=0.0)

        assert (start, end) == (5.0, 5.0)
        assert moves == []


class TestEnforceWordSafetyDomainFunction:
    """D6, every guard after word snap: re-checks word safety with no padding added --
    padding must never accumulate across guards that merely re-verify a boundary they
    didn't move (the bug this function's split from `snap_to_word` fixes)."""

    def test_a_boundary_that_lands_inside_a_word_is_pushed_to_its_edge_with_no_pad_added(self):
        words = [Word("a", 10.0, 11.0)]

        start, end, moves = candidate_domain.enforce_word_safety(10.5, 20.0, words)

        assert start == 10.0  # pushed to the word's own start, not padded further
        assert end == 20.0  # untouched -- outside any word
        assert [m.boundary for m in moves] == ["start"]

    def test_a_safe_boundary_is_never_modified(self):
        words = [Word("a", 10.0, 11.0)]

        result = candidate_domain.enforce_word_safety(5.0, 20.0, words)

        assert result == (5.0, 20.0, [])


class TestDurationClampDomainFunction:
    """D6 guard 2 / D3: too short -> extend the end outward; too long -> pull the end
    inward; the one retry moves the start the other way; still outside -> drop
    (`None`, a normal success-path outcome per spec-mvp.md :233)."""

    def test_too_short_extends_the_end_to_the_next_word_end_reaching_lo(self):
        words = [Word(f"w{i}", i * 5.0, i * 5.0 + 1.0) for i in range(10)]

        result = candidate_domain.clamp_duration(
            0.0, 2.0, words, lo_seconds=20, hi_seconds=60, retries=1
        )

        assert result is not None
        start, end, moves = result
        assert start == 0.0
        assert 20 <= end - start <= 60
        assert moves[0].guard == "duration_clamp"
        assert moves[0].boundary == "end"

    def test_too_long_pulls_the_end_in_to_the_last_word_end_within_hi(self):
        words = [Word(f"w{i}", i * 5.0, i * 5.0 + 1.0) for i in range(30)]

        result = candidate_domain.clamp_duration(
            0.0, 140.0, words, lo_seconds=10, hi_seconds=60, retries=1
        )

        assert result is not None
        start, end, moves = result
        assert 10 <= end - start <= 60
        assert moves[0].guard == "duration_clamp"
        assert moves[0].boundary == "end"

    def test_the_retry_moves_the_start_when_the_end_alone_cannot_reach_lo(self):
        # Plenty of words *before* start=100 (0, 10, ..., 90) but none after 102 --
        # attempt 0 (move the end) finds nothing to extend to; the retry (move the
        # start) reaches back into the earlier words instead.
        words = [Word(f"p{i}", i * 10.0, i * 10.0 + 1.0) for i in range(10)] + [
            Word("q0", 100.0, 101.0),
            Word("q1", 101.0, 102.0),
        ]

        result = candidate_domain.clamp_duration(
            100.0, 102.0, words, lo_seconds=30, hi_seconds=90, retries=1
        )

        assert result is not None
        start, end, moves = result
        assert start == 70.0  # nearest word start <= (102-30)=72
        assert end == 102.0
        assert moves[0].guard == "duration_clamp"
        assert moves[0].boundary == "start"

    def test_still_outside_after_the_one_retry_drops_the_candidate(self):
        # No words at all outside the quote's own span -- neither the end nor the
        # (retried) start has anywhere real to extend to.
        words = [Word("q0", 100.0, 101.0), Word("q1", 101.0, 102.0)]

        result = candidate_domain.clamp_duration(
            100.0, 102.0, words, lo_seconds=30, hi_seconds=60, retries=1
        )

        assert result is None

    def test_a_candidate_at_the_very_start_of_the_source_cannot_retry_before_zero(self):
        """Probe (e): no words at all before t=0 (there never can be) -- the retry's
        own `_nearest_word_start_at_or_before` finds nothing to move the start into,
        same as `_nearest_word_end_at_or_after` finding nothing past the last word;
        the Candidate drops cleanly, no negative timestamp is ever produced."""
        words = [Word("q0", 0.0, 1.0), Word("q1", 1.0, 2.0)]

        result = candidate_domain.clamp_duration(
            0.0, 2.0, words, lo_seconds=30, hi_seconds=60, retries=1
        )

        assert result is None

    def test_zero_retries_configured_drops_immediately_without_moving_the_start(self):
        """`duration_clamp_retries=0` is a legal config value (`range(0+1)` == one
        attempt, the end-move only) -- the start-move retry branch must never run."""
        words = [Word("q0", 100.0, 101.0), Word("q1", 101.0, 102.0)] + [
            Word(f"p{i}", i * 10.0, i * 10.0 + 1.0) for i in range(10)
        ]

        result = candidate_domain.clamp_duration(
            100.0, 102.0, words, lo_seconds=30, hi_seconds=60, retries=0
        )

        assert result is None  # the end alone (nothing past 102.0) can't reach 30s


class TestOverlapDedupeDomainFunction:
    """D6 guard 3 / D4: any non-zero interval overlap loses to the higher score, ties
    broken by the earlier start; every pair is compared, not just adjacent ones."""

    def test_overlapping_intervals_the_higher_score_wins(self):
        intervals = [
            candidate_domain.Interval(id=0, start=0, end=10, score=50),
            candidate_domain.Interval(id=1, start=5, end=15, score=90),
        ]

        assert candidate_domain.dedupe_overlaps(intervals) == [1]

    def test_non_overlapping_intervals_both_survive(self):
        intervals = [
            candidate_domain.Interval(id=0, start=0, end=10, score=50),
            candidate_domain.Interval(id=1, start=10, end=20, score=90),
        ]

        assert set(candidate_domain.dedupe_overlaps(intervals)) == {0, 1}

    def test_ties_break_on_the_earlier_start(self):
        intervals = [
            candidate_domain.Interval(id=0, start=5, end=15, score=50),
            candidate_domain.Interval(id=1, start=0, end=10, score=50),
        ]

        assert candidate_domain.dedupe_overlaps(intervals) == [1]

    def test_every_pair_is_compared_not_just_adjacent(self):
        # All three mutually overlap; the highest score (id=2) wins even though it
        # isn't the first or the last in start order.
        intervals = [
            candidate_domain.Interval(id=0, start=0, end=10, score=60),
            candidate_domain.Interval(id=1, start=3, end=13, score=70),
            candidate_domain.Interval(id=2, start=6, end=16, score=80),
        ]

        assert candidate_domain.dedupe_overlaps(intervals) == [2]


class TestPauseSnapDomainFunction:
    """D6 guard 4 / D5: a boundary snaps to the nearest inter-word gap >=
    `min_gap_seconds` within `max_shift_seconds`; a start lands at the gap's end minus
    pad, an end at the gap's start plus pad -- only a gap whose near edge `t` has
    already reached qualifies, so the move never crosses real content to get there
    (review finding -- see the regression test below)."""

    def test_start_snaps_earlier_into_the_preceding_gap(self):
        words = [Word("a", 0.0, 1.0), Word("b", 1.0, 2.0), Word("c", 2.5, 3.5)]
        # The clip currently starts exactly at "c"; a 0.5s pause precedes it.

        start, _end, moves = candidate_domain.snap_to_pause(
            2.5, 3.5, words, min_gap_seconds=0.3, max_shift_seconds=1.0, pad_seconds=0.05
        )

        assert start == 2.45  # gap (2.0, 2.5): max(2.0, 2.5-0.05)
        assert [m.boundary for m in moves] == ["start"]

    def test_end_snaps_later_into_the_following_gap(self):
        words = [Word("a", 0.0, 1.0), Word("b", 1.0, 2.0), Word("c", 2.5, 3.5)]
        # The clip currently ends exactly at "b"; a 0.5s pause follows it.

        _start, end, moves = candidate_domain.snap_to_pause(
            0.0, 2.0, words, min_gap_seconds=0.3, max_shift_seconds=1.0, pad_seconds=0.05
        )

        assert end == 2.05  # gap (2.0, 2.5): min(2.5, 2.0+0.05)
        assert [m.boundary for m in moves] == ["end"]

    def test_an_in_clip_pause_ahead_of_the_boundary_never_eats_content(self):
        # Review finding: a short pause *inside* the clip (after the current start,
        # e.g. a mid-sentence breath) must never be considered at all for a start
        # snap, even if it would be numerically closer than the real pre-clip
        # silence -- only the pre-clip gap may win.
        words = [
            Word("pre", 9.0, 9.5),
            Word("first", 10.0, 10.2),  # clip starts here
            Word("breath", 10.6, 10.8),  # in-clip gap (10.2, 10.6) -- must be ignored
            Word("rest", 10.8, 11.0),
        ]

        start, _end, moves = candidate_domain.snap_to_pause(
            10.0, 11.0, words, min_gap_seconds=0.3, max_shift_seconds=2.0, pad_seconds=0.15
        )

        assert start == 9.85  # gap (9.5, 10.0): max(9.5, 10.0-0.15) -- pre-clip, not in-clip
        assert moves[0].boundary == "start"

    def test_a_gap_smaller_than_the_minimum_is_ignored(self):
        words = [Word("a", 0.0, 1.0), Word("b", 1.1, 2.0)]  # 0.1s gap < 0.3s minimum

        start, end, moves = candidate_domain.snap_to_pause(
            0.5, 1.5, words, min_gap_seconds=0.3, max_shift_seconds=5.0, pad_seconds=0.1
        )

        assert (start, end, moves) == (0.5, 1.5, [])

    def test_a_qualifying_gap_beyond_the_max_shift_is_ignored(self):
        # A 49.5s gap -- real and well over the 0.3s minimum -- but the boundary sits
        # deep inside it, far from either edge the guard would snap to.
        words = [Word("a", 0.0, 0.5), Word("b", 50.0, 51.0)]

        start, end, moves = candidate_domain.snap_to_pause(
            25.0, 25.0, words, min_gap_seconds=0.3, max_shift_seconds=2.0, pad_seconds=0.1
        )

        assert (start, end, moves) == (25.0, 25.0, [])


class TestSceneSnapDomainFunction:
    """D6 guard 5 / D7: the nearest detected cut within the window wins; no cuts
    leaves the boundary unchanged."""

    def test_the_nearest_cut_wins(self):
        assert candidate_domain.snap_to_scene(10.0, [8.5, 11.9]) == 8.5

    def test_no_cuts_leaves_the_boundary_unchanged(self):
        assert candidate_domain.snap_to_scene(10.0, []) == 10.0


class TestSummarizeGuardMovesDomainFunction:
    """Persisted `snap` column (orchestrator decision): a compact guard-move summary,
    not the KAN-94 match-provenance string -- zero-delta measurement entries (scene
    snap's own CPU-cost record) don't count as a "move"."""

    def test_only_nonzero_delta_moves_are_summarized_per_boundary(self):
        moves = [
            {"guard": "word_snap", "boundary": "end", "delta_s": 0.15},
            {"guard": "duration_clamp", "boundary": "end", "delta_s": 29.45},
            {"guard": "scene_snap", "boundary": "start", "delta_s": 0.0},
            {"guard": "scene_snap", "boundary": "end", "delta_s": 0.0},
        ]

        assert segmentation_engine.summarize_guard_moves(moves) == "none/word_snap+duration_clamp"

    def test_a_reverted_move_is_suffixed(self):
        moves = [{"guard": "pause_snap", "boundary": "start", "delta_s": 1.0, "reverted": True}]

        assert segmentation_engine.summarize_guard_moves(moves) == "pause_snap~/none"

    def test_no_moves_is_none_slash_none(self):
        assert segmentation_engine.summarize_guard_moves([]) == "none/none"


class TestNoCandidateBoundaryFallsInsideAWordRealTranscript:
    """AC1, on real data: the RU fixture's ASR hyphen-splits Russian compound words
    across separate tokens (31 of 3031 words start with a bare "-"), the exact defect
    the index+quote schema and this AC exist to survive."""

    def test_no_persisted_boundary_lands_inside_a_word(
        self,
        client,
        sign_in_as,
        grant_credits,
        blob_store,
        media,
        drain,
        segmentation,
        transcription,
        clean_database,
    ):
        words = load_transcript("ru")
        transcription.words = words
        segmentation.responses = [SegmentationResult(candidates=load_candidates("ru"))]
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _ready_source_video(
            client, blob_store, media, drain, duration_seconds=600
        )
        confirmed = _confirm_with_count(client, source_video_id, candidate_count=10)
        assert confirmed.status_code == 201
        analysis_id = confirmed.json()["analysis_id"]

        drain()

        rows = _candidates(clean_database, analysis_id)
        assert len(rows) >= 1
        for row in rows:
            assert not any(w.start < row.start_seconds < w.end for w in words)
            assert not any(w.start < row.end_seconds < w.end for w in words)


class TestDurationClampFitsEveryCandidateInsideTheWindowRealTranscript:
    """AC2, on real data: window [30, 180] is the RU fixture's own generator-run
    window; 4 of its 6 real candidates come back under the 30s floor (ADR 0003's own
    cited "4 of 6 clips below the duration floor" for DeepSeek-no-critic on RU), so
    every surviving Candidate needs the clamp, and at least one needs the retry (D3)."""

    def test_every_persisted_candidate_is_inside_the_window_and_the_retry_fires(
        self,
        client,
        sign_in_as,
        grant_credits,
        blob_store,
        media,
        drain,
        segmentation,
        transcription,
        clean_database,
    ):
        words = load_transcript("ru")
        transcription.words = words
        segmentation.responses = [SegmentationResult(candidates=load_candidates("ru"))]
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _ready_source_video(
            client, blob_store, media, drain, duration_seconds=600
        )
        confirmed = _confirm_with_count(client, source_video_id, candidate_count=10)
        analysis_id = confirmed.json()["analysis_id"]

        drain()

        rows = _candidates(clean_database, analysis_id)
        assert len(rows) >= 1
        for row in rows:
            assert 30 <= row.end_seconds - row.start_seconds <= 180
        assert any(
            any(
                m["guard"] == "duration_clamp" and m["boundary"] == "start" for m in row.guard_moves
            )
            for row in rows
        )


class TestOverlapDedupeCollapsesSeamDuplicatesRealTranscript:
    """AC3/D4, the chunked (seam) scenario: a small forced chunk threshold makes the
    RU transcript span >= 2 heavily-overlapping chunks (spec-mvp.md :229 -- overlap is
    what a Candidate longer than the seam needs to be found whole in either chunk it
    straddles); the fake generator proposes the same two real RU moments from every
    chunk it's asked about, so the same absolute clip is genuinely re-proposed across
    the seam -- exactly what the overlap guard, not a separate seam step, must
    collapse (there is no separate seam-dedupe mechanism, D6/spec-mvp.md :229)."""

    def test_the_same_real_moment_proposed_from_two_chunks_survives_once(
        self,
        client,
        sign_in_as,
        grant_credits,
        blob_store,
        media,
        drain,
        ports,
        config,
        clean_database,
    ):
        words = load_transcript("ru")
        ru_candidates = load_candidates("ru")
        ports.transcription.words = words
        # FakeSegmentation repeats its last response for every call beyond the list --
        # every chunk sees, and proposes, the exact same two real quotes.
        ports.segmentation.responses = [
            SegmentationResult(candidates=[ru_candidates[0], ru_candidates[5]])
        ]
        # threshold ~1400s, overlap 1380s (step 20s): the RU transcript's own ~1412s
        # span then splits into exactly 2 chunks, 20s apart -- well inside either
        # real candidate's own (guard-clamped, >=30s) duration, so each real moment's
        # two per-chunk copies genuinely overlap in absolute time.
        cap = round(1400 * 8000 / 0.95)
        custom_config = _with_transcription_server(
            config, vendor_byte_cap_bytes=cap, chunk_overlap_seconds=1380
        )
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _ready_source_video(
            client, blob_store, media, drain, duration_seconds=1412.1
        )
        confirmed = client.post(
            f"/source-videos/{source_video_id}/analysis/confirm",
            json={
                "preset": "standard",
                "lo_seconds": 30,
                "hi_seconds": 180,
                "candidate_count": 10,
            },
        )
        assert confirmed.status_code == 201
        analysis_id = UUID(confirmed.json()["analysis_id"])

        _drain_with(clean_database, ports, custom_config)()

        with clean_database.connection() as conn:
            chunks = api_store.transcript_chunks(conn, analysis_id=analysis_id)
        assert len(chunks) >= 2  # the transcript really did span >=2 chunks

        rows = _candidates(clean_database, analysis_id)
        assert len(rows) == 2  # one survivor per real, non-overlapping moment
        # No two persisted Candidates overlap (AC3), even though every chunk proposed
        # the same two moments.
        for a in rows:
            for b in rows:
                if a.id != b.id:
                    assert not (a.start_seconds < b.end_seconds and b.start_seconds < a.end_seconds)


class TestPauseSnapUsesOnlyWordGapsNoAudioPass:
    """AC4/D5: pause snap is free from the gaps between ASR word timestamps -- no
    `silencedetect` pass, no new dependency (ADR 0003). Structural: the domain
    function's own signature takes only words/floats, and the segmentation phase adds
    no `Media.extract_audio_chunk` call beyond what transcription already paid for."""

    def test_snap_to_pause_takes_no_port_or_io_argument(self):
        import inspect

        params = set(inspect.signature(candidate_domain.snap_to_pause).parameters)

        assert params == {
            "start",
            "end",
            "words",
            "min_gap_seconds",
            "max_shift_seconds",
            "pad_seconds",
        }

    def test_the_segmentation_phase_adds_no_new_audio_extraction_call(self, analyze, drain, media):
        _source_video_id, _analysis_id = analyze()

        drain()

        # One extract_audio_chunk call for the single (unchunked) transcript chunk --
        # the guard chain that runs afterward, pause snap included, adds none.
        assert len(media.extracted) == 1


class TestSceneSnapRunsOnlyOnTheConfiguredWindow:
    """AC5: scene-change snap runs on +-`scene_snap_window_seconds` around each
    surviving boundary only -- never a full-source scan."""

    def test_the_media_port_is_called_with_exactly_the_configured_window_per_boundary(
        self, analyze, drain, media, config, clean_database
    ):
        _source_video_id, analysis_id = analyze()

        drain()

        [row] = _candidates(clean_database, analysis_id)
        window = config.setting("segmentation", "scene_snap_window_seconds")
        assert len(media.scene_cut_calls) == 2  # exactly one window per boundary
        assert media.scene_cut_calls[0]["window"] == (
            max(0.0, row.start_seconds - window),
            row.start_seconds + window,
        )
        assert media.scene_cut_calls[1]["window"] == (
            max(0.0, row.end_seconds - window),
            row.end_seconds + window,
        )


class TestSceneSnapCpuMeasuredNotAssumed:
    """AC5/AC6/D7: CPU cost is measured, not assumed -- every persisted Candidate
    carries a scene_snap `guard_moves` entry for both boundaries, with a real
    `cpu_s`, whether or not a cut was found; a cut that is found moves the boundary."""

    def test_every_candidate_carries_a_scene_snap_cpu_entry_for_both_boundaries(
        self, analyze, drain, clean_database
    ):
        _source_video_id, analysis_id = analyze()

        drain()

        [row] = _candidates(clean_database, analysis_id)
        scene_moves = [m for m in row.guard_moves if m["guard"] == "scene_snap"]
        assert {m["boundary"] for m in scene_moves} == {"start", "end"}
        assert all(isinstance(m.get("cpu_s"), int | float) for m in scene_moves)

    def test_a_detected_cut_within_the_window_moves_the_boundary(
        self, analyze, drain, clean_database, media
    ):
        # The default fixture's guarded end lands at 31.0s (window [29, 33]) -- script
        # a cut at 30.2s in that window only.
        media.scene_cut_windows = [
            SceneCutWindow(cuts=[], cpu_seconds=0.05),
            SceneCutWindow(cuts=[30.2], cpu_seconds=0.07),
        ]

        _source_video_id, analysis_id = analyze()

        drain()

        [row] = _candidates(clean_database, analysis_id)
        assert row.end_seconds == 30.2
        [end_move] = [
            m for m in row.guard_moves if m["guard"] == "scene_snap" and m["boundary"] == "end"
        ]
        assert end_move["delta_s"] == pytest.approx(-0.8)
        assert not end_move.get("reverted")


class TestSceneCutsFaultIsolatedLikeTheCriticNeverFailsTheWholeAttempt:
    """Review r3 BLOCKER: scene-snap is the same kind of additive, optional refinement
    as the critic (ADR 0003 -- a pure nudge that can never drop a Candidate on its own,
    AC5), so a `Media.scene_cuts` adapter error (a network blip on the signed URL, an
    opencv/PySceneDetect error) must not fail the whole Analysis after word-snap/
    duration-clamp/dedupe/pause-snap already produced usable Candidates
    (spec-mvp.md :233 -- "A critic error ... all still succeed"). Before this fix
    `_segment_analysis` had no try/except around the port call at all, unlike the
    critic three guard-steps earlier in the same loop."""

    def test_a_scene_cuts_adapter_error_keeps_the_candidate_and_the_job_succeeds(
        self, analyze, drain, clean_database, media
    ):
        media.scene_cuts_raises = True

        _source_video_id, analysis_id = analyze()

        drain()

        with clean_database.connection() as conn:
            [(status,)] = conn.execute(
                "SELECT status FROM job WHERE kind = 'analysis' ORDER BY attempt DESC LIMIT 1"
            ).fetchall()
        assert status == "succeeded"  # not "failed" -- the scene-snap error is tolerated

        [row] = _candidates(clean_database, analysis_id)
        # The Candidate keeps its pre-scene-snap (word-snap/duration-clamp/pause-snap
        # guarded) boundaries -- scene-snap never ran to completion, so it never moved
        # them.
        assert row.end_seconds > row.start_seconds
        # Review r3 round-2 minor: unified on "scene_snap" for both the happy path
        # and the error path -- same logical guard, one provenance name -- rather
        # than a separately-named "scene_change" for the error entry.
        [error_move] = [m for m in row.guard_moves if m["guard"] == "scene_snap" and m.get("error")]
        assert error_move["error"] is True
        assert isinstance(error_move["reason"], str) and error_move["reason"]
        # No successful scene_snap entry -- the guard never got as far as recording one.
        assert not any(m["guard"] == "scene_snap" and not m.get("error") for m in row.guard_moves)

    def test_every_surviving_candidates_own_scene_cuts_failure_is_tolerated_independently(
        self, analyze, drain, clean_database, media, transcription, segmentation
    ):
        """Consistency (D10): the fix does not special-case "only the first call
        raises" -- every Candidate's own scene_cuts call independently fails and is
        independently tolerated, so an Analysis with several surviving Candidates
        still succeeds in full, not just its first Candidate."""
        words, quotes = _spaced_candidate_words(2)
        transcription.words = words
        media.scene_cuts_raises = True
        segmentation.responses = [
            SegmentationResult(
                candidates=[
                    RawCandidate(
                        start_idx=quotes[0][0],
                        end_idx=quotes[0][0],
                        title="a",
                        start_quote=quotes[0][1],
                        end_quote=quotes[0][2],
                        reason="r",
                        score=90,
                    ),
                    RawCandidate(
                        start_idx=quotes[1][0],
                        end_idx=quotes[1][0],
                        title="b",
                        start_quote=quotes[1][1],
                        end_quote=quotes[1][2],
                        reason="r",
                        score=80,
                    ),
                ]
            )
        ]

        _source_video_id, analysis_id = analyze()
        drain()

        rows = _candidates(clean_database, analysis_id)
        assert len(rows) == 2  # both survive, neither discarded by the shared failure
        for row in rows:
            assert any(m["guard"] == "scene_snap" and m.get("error") for m in row.guard_moves)


class TestSceneChangeRealAdapterMeasuredNotAssumed:
    """D7: "measured, not assumed" -- the real PySceneDetect AdaptiveDetector, run
    through `FfmpegMedia.scene_cuts`, against a tiny ffmpeg-generated synthetic video
    with a hard colour change at a known time. Skipped when ffmpeg/scenedetect aren't
    installed (both are here: ffmpeg at /opt/homebrew/bin, scenedetect via
    pyproject.toml)."""

    @pytest.mark.skipif(
        not (FFMPEG_AVAILABLE and SCENEDETECT_AVAILABLE),
        reason="ffmpeg and/or scenedetect not available",
    )
    def test_a_hard_cut_is_found_within_tolerance_and_cpu_is_measured(self, tmp_path):
        video_path = tmp_path / "cut.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=c=red:s=64x64:d=4:r=10",
                "-f",
                "lavfi",
                "-i",
                "color=c=blue:s=64x64:d=4:r=10",
                "-filter_complex",
                "[0:v][1:v]concat=n=2:v=1:a=0",
                str(video_path),
            ],
            check=True,
            capture_output=True,
        )

        class _LocalPathBlobStore:
            def signed_download_url(self, key: str, *, expires_in: int) -> str:
                return key  # a plain filesystem path works the same as a signed URL

        media = FfmpegMedia(blob_store=_LocalPathBlobStore())

        [window] = media.scene_cuts(str(video_path), windows=[(2.0, 6.0)])

        assert window.cuts  # the hard cut at t=4.0s was found
        assert abs(window.cuts[0] - 4.0) < 0.5  # within tolerance
        assert window.cpu_seconds > 0  # a real measurement, not a placeholder


class TestApiHasNoMediaRefusesSceneCuts:
    """Review r2 MAJOR: `ApiHasNoMedia` (api/main.py) overrides every other `Media`
    method to raise -- ADR 0002's fail-fast pattern, so an accidental future API-side
    call fails loudly instead of doing the wrong thing. KAN-95 added `scene_cuts` to
    the `Media` Protocol without a matching override, so it silently inherited the
    Protocol's own stub body and returned `None` instead of raising. `vidrezo.api.main`
    builds a real `app = build_app()` at import time (real `ConnectionPool`, real
    `boto3.client("sqs")`/`boto3.client("s3")` calls) -- `build_pool` is mocked here so
    the import stays a pure, fast unit test of the class itself, not an integration
    test of app startup.

    Review r2 round 2 MAJOR (fixed here): the test as first written mocked only
    `build_pool` and depended on ambient AWS credentials/region for the two `boto3`
    client constructions, and -- worse -- depended on `test_db.py` (alphabetically
    first) having already imported `vidrezo.api.main` in this same process, which
    left this test's own env vars as dead code once the module was cached. Both are
    fixed the same way `tests/test_db.py::TestRealPoolsRouteThroughBuildPool` already
    does it: dummy `AWS_DEFAULT_REGION`/`AWS_ACCESS_KEY_ID`/`AWS_SECRET_ACCESS_KEY`
    via `monkeypatch` (boto3 needs a resolvable region to construct a client at all,
    independent of whatever mocks `build_pool`), plus an explicit `importlib.reload`
    when the module is already in `sys.modules` -- so `build_app()` (and its `boto3`
    calls) genuinely re-runs inside this test's own patched environment regardless of
    collection order, `-k` filtering, or which test happens to import the module
    first."""

    def test_scene_cuts_raises_instead_of_silently_returning_none(self, monkeypatch):
        import importlib
        import sys
        from unittest.mock import MagicMock, patch

        monkeypatch.setenv("VIDREZO_DATABASE_URL", "postgresql://unused/unused")
        monkeypatch.setenv("VIDREZO_QUEUE_URL", "https://example.invalid/queue")
        monkeypatch.setenv("VIDREZO_DEAD_LETTER_QUEUE_URL", "https://example.invalid/dlq")
        monkeypatch.setenv("VIDREZO_MEDIA_BUCKET", "unused-bucket")
        monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
        monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
        monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
        with patch("vidrezo.db.build_pool", return_value=MagicMock()):
            if "vidrezo.api.main" in sys.modules:
                importlib.reload(sys.modules["vidrezo.api.main"])
                from vidrezo.api.main import ApiHasNoMedia
            else:
                from vidrezo.api.main import ApiHasNoMedia

        with pytest.raises(RuntimeError, match="scene cuts"):
            ApiHasNoMedia().scene_cuts("some-key", windows=[(0.0, 2.0)])


class TestGuardMovesProvenanceShape:
    """AC6: every guard_moves entry names the guard, the boundary it moved, and the
    delta -- the shape spec-mvp.md/ADR 0003/the ticket describe."""

    def test_every_entry_has_guard_boundary_and_delta_s(self, analyze, drain, clean_database):
        _source_video_id, analysis_id = analyze()

        drain()

        [row] = _candidates(clean_database, analysis_id)
        assert row.guard_moves  # this fixture always needs word_snap + duration_clamp
        for move in row.guard_moves:
            assert move["guard"] in {
                "word_snap",
                "duration_clamp",
                "pause_snap",
                "scene_snap",
                "critic",
            }
            assert move["boundary"] in {"start", "end"}
            assert isinstance(move.get("delta_s"), int | float)


class TestNoSpeakerOrDiarizationLogicAnywhere:
    """AC7: exactly five guards ship -- word snap, duration clamp, overlap dedupe,
    pause snap, scene-change snap. Speaker-turn snap does not ship (spec-mvp.md :225;
    ADR 0003: no diarization, only Deepgram returns speaker labels)."""

    def test_domain_candidate_defines_exactly_the_five_guard_functions(self):
        # Positive enumeration, not a comment/docstring string search (this module's
        # own comments and docstrings correctly *mention* "speaker-turn" to explain
        # why it's absent -- a substring search would misfire on that prose). Asserts
        # the module's actual public callables are exactly KAN-94's two
        # (tier_for/apply_critic_extension) plus the five KAN-95 guards -- no 6th,
        # stubbed or otherwise.
        import inspect

        module = candidate_domain
        public_callables = {
            name
            for name, obj in vars(module).items()
            if inspect.isfunction(obj)
            and not name.startswith("_")
            and obj.__module__ == module.__name__
        }
        kan94_functions = {"tier_for", "apply_critic_extension"}
        guard_functions = {
            "snap_to_word",
            "enforce_word_safety",
            "clamp_duration",
            "dedupe_overlaps",
            "snap_to_pause",
            "snap_to_scene",
        }
        assert public_callables - kan94_functions == guard_functions
        assert not any("speaker" in name.lower() for name in public_callables)

    def test_only_the_five_guard_names_ever_appear_in_persisted_provenance(
        self,
        client,
        sign_in_as,
        grant_credits,
        blob_store,
        media,
        drain,
        segmentation,
        transcription,
        clean_database,
    ):
        # Review r3 round-2 minor: the scene guard used to persist its error-path
        # entries under a different name ("scene_change") than its happy-path ones
        # ("scene_snap"), which this whitelist never caught since nothing here used to
        # exercise the error path. Forcing scene_cuts to raise proves the fix actually
        # keeps every guard_moves entry -- happy path and error path alike -- under one
        # name.
        media.scene_cuts_raises = True
        words = load_transcript("ru")
        transcription.words = words
        segmentation.responses = [SegmentationResult(candidates=load_candidates("ru"))]
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _ready_source_video(
            client, blob_store, media, drain, duration_seconds=600
        )
        confirmed = _confirm_with_count(client, source_video_id, candidate_count=10)
        analysis_id = confirmed.json()["analysis_id"]

        drain()

        rows = _candidates(clean_database, analysis_id)
        guard_names = {m["guard"] for row in rows for m in row.guard_moves}
        assert guard_names <= {"word_snap", "duration_clamp", "pause_snap", "scene_snap"}
        assert any(
            m["guard"] == "scene_snap" and m.get("error") for row in rows for m in row.guard_moves
        )


def _guarded(
    *, title: str, score: int, start: float, end: float
) -> "segmentation_engine.GuardedCandidate":
    return segmentation_engine.GuardedCandidate(
        candidate=segmentation_engine.MatchedCandidate(
            chunk_index=0,
            start_line_idx=0,
            end_line_idx=0,
            title=title,
            reason="r",
            score=score,
            start_quote=title,
            end_quote=title,
            start_seconds=start,
            end_seconds=end,
            match_start_ratio=1.0,
            match_end_ratio=1.0,
            snap="quote/quote",
        ),
        start_seconds=start,
        end_seconds=end,
        guard_moves=[],
    )


class TestApplyBoundaryNudgeAgainstNotYetFinalizedCandidates:
    """Probe (d)/D6/D9 repair: "a post-truncation nudge that would break the
    window/overlap is reverted and recorded, nothing dropped after truncation" -- read
    literally, this means AC3 ("no two Candidates overlap") must hold for every
    *persisted* Candidate, not only for whichever one's own nudge happened to be the
    one that moved. D9 (binding): a nudge is checked against every OTHER Candidate's
    CURRENT span -- already finalized (higher score) OR not yet processed (lower
    score, still at its pre-nudge guarded span) -- via `other_spans`, not only the
    higher-score ones already locked in. A higher-score Candidate's own nudge that
    would land on a lower-score Candidate's still-untouched span is now rejected up
    front (reverted, recorded), instead of leaving the lower Candidate to discover an
    unresolvable collision later with nothing of its own left to revert."""

    def test_a_higher_score_nudge_that_would_collide_with_a_not_yet_processed_candidate_is_reverted(
        self,
    ):
        # A (score 90) is processed first: its own scene-snap nudge proposes
        # extending the end from 19 to 22. Checked (D9) against B's CURRENT span --
        # B hasn't been processed yet, still at its own pre-nudge [21, 30] -- 22
        # would overlap it, so the nudge is reverted; A's end stays at 19.
        a = _guarded(title="a", score=90, start=10.0, end=19.0)
        b = _guarded(title="b", score=80, start=21.0, end=30.0)
        a = segmentation_engine.apply_boundary_nudge(
            a,
            "scene_snap",
            10.0,
            22.0,
            words=[],
            lo_seconds=5.0,
            hi_seconds=100.0,
            other_spans=[(b.start_seconds, b.end_seconds)],
            always_record=True,
            extra_by_boundary={"start": {"cpu_s": 0.0}, "end": {"cpu_s": 0.0}},
        )
        assert a.end_seconds == 19.0
        [end_move] = [m for m in a.guard_moves if m["boundary"] == "end"]
        assert end_move["reverted"] is True

        # B (score 80) processes next, checked against A's now-final [10, 19]. B's own
        # scene-snap finds no cut, proposing its own unchanged boundaries right back --
        # no overlap, nothing to revert.
        b = segmentation_engine.apply_boundary_nudge(
            b,
            "scene_snap",
            21.0,
            30.0,
            words=[],
            lo_seconds=5.0,
            hi_seconds=100.0,
            other_spans=[(a.start_seconds, a.end_seconds)],
            always_record=True,
            extra_by_boundary={"start": {"cpu_s": 0.0}, "end": {"cpu_s": 0.0}},
        )

        # D6/AC3: both Candidates are exactly what the real pipeline would persist.
        # They must not overlap.
        assert not (b.start_seconds < a.end_seconds and a.start_seconds < b.end_seconds)

    def test_pause_snap_shaped_no_op_that_would_stay_overlapping_gets_reverted_and_recorded(
        self,
    ):
        a_span = (10.0, 22.0)  # A, already finalized
        b = _guarded(title="b", score=80, start=21.0, end=30.0)

        b = segmentation_engine.apply_boundary_nudge(
            b,
            "pause_snap",
            21.0,  # B's own pause-snap found no gap: proposes its own start back
            30.0,  # ...and its own end back
            words=[],
            lo_seconds=5.0,
            hi_seconds=100.0,
            other_spans=[a_span],
            # always_record defaults to False, exactly like the real pause_snap/critic
            # calls in jobs/handlers.py.
        )

        # D9: a no-op proposal that would leave B overlapping A is reverted (a no-op
        # can't move B further out of the way, but the invariant break is recorded).
        assert b.start_seconds == 21.0
        assert b.end_seconds == 30.0
        assert any(m.get("reverted") for m in b.guard_moves)


class TestPostTruncationNudgeNeverLeavesRealCandidatesOverlapping:
    """D9 repair, seam level (drain()): two real-fixture (RU transcript) Candidates
    that do NOT overlap before the post-truncation guards run must still not overlap
    after -- even when the higher-score one's own scene-snap nudge would, uncorrected,
    land squarely on the lower-score one's untouched span. Regression for the defect
    `TestApplyBoundaryNudgeAgainstNotYetFinalizedCandidates` proves at the domain-
    function level, driven here through the real `_segment_analysis` handler."""

    def test_a_scripted_scene_cut_that_would_collide_two_real_candidates_is_reverted_and_recorded(
        self,
        client,
        sign_in_as,
        grant_credits,
        blob_store,
        media,
        drain,
        segmentation,
        transcription,
        clean_database,
    ):
        words = load_transcript("ru")
        transcription.words = words

        # Two candidates built from the real RU transcript's own words: word-snap +
        # duration-clamp (lo=15/hi=60, the "short" preset) settle them at A ->
        # [88.42, 106.4], B -> [106.4, 123.7] -- genuinely non-overlapping (touching
        # exactly at the shared boundary), neither needing the duration-clamp retry.
        segmentation.responses = [
            SegmentationResult(
                candidates=[
                    RawCandidate(
                        start_idx=7,
                        end_idx=10,
                        title="a",
                        start_quote="регулируют",
                        end_quote="ожидающих депортаций.",
                        reason="r",
                        score=95,
                    ),
                    RawCandidate(
                        start_idx=11,
                        end_idx=13,
                        title="b",
                        start_quote="власти",
                        end_quote="словам,",
                        reason="r",
                        score=80,
                    ),
                ]
            )
        ]
        # A (score 95, processed first) gets its end scene-snapped toward 106.9 --
        # inside B's real, not-yet-processed span. Scripted only on A's end window
        # (call order: A-start, A-end, B-start, B-end); neither B window finds a cut.
        media.scene_cut_windows = [
            SceneCutWindow(cuts=[], cpu_seconds=0.01),
            SceneCutWindow(cuts=[106.9], cpu_seconds=0.01),
            SceneCutWindow(cuts=[], cpu_seconds=0.01),
            SceneCutWindow(cuts=[], cpu_seconds=0.01),
        ]

        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _ready_source_video(
            client, blob_store, media, drain, duration_seconds=600
        )
        confirmed = client.post(
            f"/source-videos/{source_video_id}/analysis/confirm",
            json={"preset": "short", "lo_seconds": 15, "hi_seconds": 60, "candidate_count": 5},
        )
        assert confirmed.status_code == 201
        analysis_id = confirmed.json()["analysis_id"]

        drain()

        rows = {row.title: row for row in _candidates(clean_database, analysis_id)}
        assert set(rows) == {"a", "b"}
        a, b = rows["a"], rows["b"]

        # AC3: no overlap, even though A's own scene-snap nudge tried to move its end
        # into B's territory.
        assert not (a.start_seconds < b.end_seconds and b.start_seconds < a.end_seconds)
        assert a.end_seconds == pytest.approx(106.4)  # the nudge was reverted

        # D9: the reverted attempt is on the record, not silently dropped.
        [end_move] = [
            m for m in a.guard_moves if m["guard"] == "scene_snap" and m["boundary"] == "end"
        ]
        assert end_move.get("reverted") is True


class TestDedupeAndClampRunBeforeTopNKeepShortfallHonest:
    """Probe (b)/KAN-95 brief S2: dedupe and duration-clamp must drop what they drop
    BEFORE `rank_globally` truncates to `candidate_count`, or `returned_count`/the
    shortfall note lie -- a naive rank-then-dedupe order can let a since-deduped
    duplicate occupy a top-N slot a genuinely distinct, lower-scored Candidate should
    have gotten, silently shrinking the honest result by one. 6 raw proposals,
    requested count 5 (the smallest `candidate_count_options` value): two of them
    ("a" score 100, "b" score 99) are the exact same real moment (identical line +
    quotes) and must collapse to one before ranking ever runs."""

    def test_a_dedupe_drop_never_costs_a_genuinely_distinct_lower_scored_candidate_its_slot(
        self,
        client,
        sign_in_as,
        grant_credits,
        blob_store,
        media,
        drain,
        segmentation,
        transcription,
    ):
        words, quotes = _spaced_candidate_words(5)
        transcription.words = words

        def _candidate(
            title: str, score: int, line_idx: int, start_quote: str, end_quote: str
        ) -> RawCandidate:
            return RawCandidate(
                start_idx=line_idx,
                end_idx=line_idx,
                title=title,
                start_quote=start_quote,
                end_quote=end_quote,
                reason="r",
                score=score,
            )

        segmentation.responses = [
            SegmentationResult(
                candidates=[
                    _candidate("a", 100, *quotes[0]),
                    _candidate("b", 99, *quotes[0]),  # same real moment as "a"
                    _candidate("c", 80, *quotes[1]),
                    _candidate("d", 70, *quotes[2]),
                    _candidate("e", 60, *quotes[3]),
                    _candidate("f", 50, *quotes[4]),
                ]
            )
        ]
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _ready_source_video(
            client, blob_store, media, drain, duration_seconds=600
        )
        confirmed = _confirm_with_count(client, source_video_id, candidate_count=5)
        assert confirmed.status_code == 201
        analysis_id = confirmed.json()["analysis_id"]

        drain()

        body = client.get(
            f"/source-videos/{source_video_id}/analysis/{analysis_id}/candidates"
        ).json()
        # Wrong order (rank, then dedupe within the top-5): naive top-5 by raw score is
        # a(100)/b(99)/c(80)/d(70)/e(60); "b" then loses the overlap check to "a",
        # leaving only 4 rows -- a shortfall that never needed to happen, since "f"
        # (50) was right there to take the honest 5th slot. Guards-before-rank
        # (correct) gives a/c/d/e/f: 5 of 5 requested, no shortfall, "b" correctly
        # absent.
        assert (body["requested_count"], body["returned_count"]) == (5, 5)
        assert body["note"] is None
        assert {c["title"] for c in body["candidates"]} == {"a", "c", "d", "e", "f"}


class TestGuardInvariantsHoldAcrossFixturesAndPresets:
    """Probe (f): a property-style sweep -- every persisted Candidate, on both real
    transcripts (RU: real hyphen-split words; EN: a clean baseline) and every
    clip-length preset (short 15-60, standard 30-180, long 60-300), must satisfy AC1
    (no boundary inside a word), AC2 (duration inside the requested window) and AC3
    (no two persisted Candidates overlap) -- not just the one fixture/window
    combination the other real-transcript tests each happen to pick."""

    @pytest.mark.parametrize("fixture_name", ["ru", "en"])
    @pytest.mark.parametrize(
        "preset,lo,hi", [("short", 15, 60), ("standard", 30, 180), ("long", 60, 300)]
    )
    def test_every_persisted_candidate_satisfies_every_guard_invariant(
        self,
        fixture_name,
        preset,
        lo,
        hi,
        client,
        sign_in_as,
        grant_credits,
        blob_store,
        media,
        drain,
        segmentation,
        transcription,
        clean_database,
    ):
        words = load_transcript(fixture_name)
        transcription.words = words
        segmentation.responses = [SegmentationResult(candidates=load_candidates(fixture_name))]
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _ready_source_video(
            client, blob_store, media, drain, duration_seconds=600
        )
        confirmed = client.post(
            f"/source-videos/{source_video_id}/analysis/confirm",
            json={"preset": preset, "lo_seconds": lo, "hi_seconds": hi, "candidate_count": 5},
        )
        assert confirmed.status_code == 201
        analysis_id = confirmed.json()["analysis_id"]

        drain()

        rows = _candidates(clean_database, analysis_id)
        assert rows  # every (fixture, preset) combination proposes at least one survivor
        for row in rows:
            # AC2
            assert lo <= row.end_seconds - row.start_seconds <= hi
            # AC1
            assert not any(w.start < row.start_seconds < w.end for w in words)
            assert not any(w.start < row.end_seconds < w.end for w in words)
        # AC3, every pair
        for a in rows:
            for b in rows:
                if a.id != b.id:
                    assert not (a.start_seconds < b.end_seconds and b.start_seconds < a.end_seconds)


class TestWordSnapDurationBoundNeverReintroducesAWordUnsafeBoundaryAtTheSeam:
    """Review r1 round-2 MAJOR, seam-level companion to the domain test above: drives a
    chunk whose last word's own end genuinely overruns the Source Video's probed
    duration (a realistic ffprobe-vs-ASR mismatch) through the real analyze()/drain()
    seam, and asserts the persisted Candidate never lands inside that word and that
    guard_moves agrees with what was actually persisted."""

    def test_a_last_word_overrunning_the_probed_source_duration_never_persists_a_word_unsafe_end(
        self,
        client,
        sign_in_as,
        grant_credits,
        blob_store,
        media,
        drain,
        segmentation,
        transcription,
        clean_database,
    ):
        # The candidate itself sits in the transcript's last ~50s (well inside the
        # "short" preset's [15, 60] window) so duration-clamp never needs to pull it
        # away from the chunk's own last word -- but the Source Video's probed
        # duration (150.0, set below) is exactly what "short" + candidate_count=5
        # needs at the offer-table boundary (150 / typical_clip_seconds 30 == 5).
        words = [
            Word(text="Привет", start=100.0, end=100.42),
            Word(text="и", start=100.42, end=100.5),
            Word(text="добро", start=100.5, end=100.81),
            Word(text="пожаловать", start=100.81, end=149.85),
            # The chunk's own last word ends 0.5s past the probed source duration
            # (150.0) set below -- the exact shape review r1's probe reproduced.
            Word(text="текст", start=149.9, end=150.5),
        ]
        transcription.words = words
        segmentation.responses = [
            SegmentationResult(
                candidates=[
                    RawCandidate(
                        start_idx=0,
                        end_idx=0,
                        title="t",
                        start_quote="Привет и",
                        end_quote="добро пожаловать",
                        reason="r",
                        score=85,
                    )
                ]
            )
        ]
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _ready_source_video(
            client, blob_store, media, drain, duration_seconds=150.0
        )
        confirmed = client.post(
            f"/source-videos/{source_video_id}/analysis/confirm",
            json={"preset": "short", "lo_seconds": 15, "hi_seconds": 60, "candidate_count": 5},
        )
        assert confirmed.status_code == 201
        analysis_id = confirmed.json()["analysis_id"]

        drain()

        rows = _candidates(clean_database, analysis_id)
        assert len(rows) == 1
        row = rows[0]

        # AC1: the persisted end must never land inside the overrunning word, even
        # though it exceeds the probed duration (150.0) by design -- AC1 wins.
        assert not (149.9 < row.end_seconds < 150.5)
        assert row.end_seconds == 150.5

        # guard_moves must agree with what was actually persisted, not go silent the
        # way the pre-fix code did when the pre/post-clamp values happened to match.
        word_snap_end_moves = [
            m for m in row.guard_moves if m["guard"] == "word_snap" and m["boundary"] == "end"
        ]
        assert word_snap_end_moves
        assert word_snap_end_moves[-1]["after"] == row.end_seconds


class TestGuardChainToleratesWordsOutOfChronologicalOrder:
    """Review r3 nit: `_word_containing` (domain/candidate.py) scans `words` in list
    order and returns the first containing match -- correct for real, non-overlapping
    ASR output, but order-sensitive in principle. Fixed by sorting once at the single
    point a chunk's words enter the whole guard chain (jobs/handlers.py), not inside
    the domain helper itself. This drives a vendor response scrambled out of
    chronological order through the real seam and confirms AC1 still holds."""

    def test_a_scrambled_word_order_from_the_vendor_still_guards_correctly(
        self, analyze, drain, clean_database, transcription
    ):
        words = [
            Word(text="Привет", start=0.0, end=0.42),
            Word(text="и", start=0.42, end=0.5),
            Word(text="добро", start=0.5, end=0.81),
            Word(text="пожаловать", start=0.81, end=1.4),
            Word(text="сегодня", start=5.0, end=5.5),
            Word(text="мы", start=5.5, end=5.7),
            Word(text="здесь", start=30.5, end=31.0),
            Word(text="ладно", start=31.0, end=31.4),
        ]
        transcription.words = list(reversed(words))  # scrambled, not chronological

        _source_video_id, analysis_id = analyze()
        drain()

        rows = _candidates(clean_database, analysis_id)
        assert rows
        for row in rows:
            # AC1, against the real (chronologically-ordered) words -- proves the
            # pipeline didn't just get lucky with whichever word list order happened
            # to be checked first.
            assert not any(w.start < row.start_seconds < w.end for w in words)
            assert not any(w.start < row.end_seconds < w.end for w in words)


class TestNoSpeakerOrDiarizationIdentifierAnywhereInSrc:
    """Probe (h): a repo-wide check, not scoped to `domain/candidate.py` alone --
    `TestNoSpeakerOrDiarizationLogicAnywhere` above only enumerates that one module's
    public functions. AST-based (not a substring grep) so it can't misfire on the
    explanatory prose already in `defaults.toml`/this module's own comments/docstrings
    that correctly *mention* "speaker"/"diarization" to explain why the guard is
    absent -- only actual Python identifiers (names, function/class defs, attribute
    access, arguments) count."""

    def test_no_python_identifier_under_src_vidrezo_names_speaker_or_diarization(self):
        import ast
        from pathlib import Path

        root = Path(__file__).resolve().parents[1] / "src" / "vidrezo"
        offenders: list[str] = []
        for path in sorted(root.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                name = (
                    getattr(node, "id", None)
                    or getattr(node, "name", None)
                    or getattr(node, "attr", None)
                    or getattr(node, "arg", None)
                )
                if name and ("speaker" in name.lower() or "diariz" in name.lower()):
                    offenders.append(f"{path.relative_to(root)}:{node.lineno}:{name}")
        assert offenders == []
