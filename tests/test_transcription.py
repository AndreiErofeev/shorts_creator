import copy
import json
from datetime import timedelta
from uuid import UUID

import httpx
import pytest

from vidrezo.api import store as api_store
from vidrezo.config import Config
from vidrezo.engine.analysis import chunk_threshold_seconds, plan_chunks
from vidrezo.ports.transcription import (
    BATCH_API_PATH_PREFIXES,
    BatchApiRefused,
    HttpTranscription,
    vendor_profile_from_config,
)
from vidrezo.workers.wiring import build_transcription

FIFTY_FIVE_MINUTES = 55 * 60


def _upload_request():
    return {
        "kind": "upload",
        "filename": "talk.mp4",
        "declared_bytes": 1000,
        "rights_attested": True,
    }


def _ready_source_video(client, blob_store, media, drain, *, duration_seconds: float) -> str:
    created = client.post("/source-videos", json=_upload_request()).json()
    blob_store.mark_parts_uploaded(created["upload"]["upload_id"], [1])
    media.probed_duration_seconds = duration_seconds
    client.post(f"/source-videos/{created['id']}/complete")
    drain()
    return created["id"]


def _confirm(client, source_video_id: str):
    body = {"preset": "standard", "lo_seconds": 30, "hi_seconds": 180, "candidate_count": 10}
    return client.post(f"/source-videos/{source_video_id}/analysis/confirm", json=body)


@pytest.fixture
def analyze(client, sign_in_as, grant_credits, blob_store, media, drain):
    """Signs in, grants enough Credits, and confirms an Analysis on a ready Source Video
    of the given length. Returns (source_video_id, analysis_id); the Analysis Job is
    queued, not drained."""

    def run(*, duration_seconds: float = 600) -> tuple[str, UUID]:
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _ready_source_video(
            client, blob_store, media, drain, duration_seconds=duration_seconds
        )
        confirmed = _confirm(client, source_video_id)
        assert confirmed.status_code == 201
        return source_video_id, UUID(confirmed.json()["analysis_id"])

    return run


def _chunks(pool, analysis_id: UUID) -> list[api_store.TranscriptChunkRow]:
    with pool.connection() as conn:
        return api_store.transcript_chunks(conn, analysis_id=analysis_id)


def _analysis_jobs(pool) -> list[tuple[str, int, int]]:
    with pool.connection() as conn:
        return conn.execute(
            "SELECT status, attempt, vendor_cost_microcents FROM job WHERE kind = 'analysis'"
            " ORDER BY attempt"
        ).fetchall()


def _with_server(config: Config, **transcription_overrides) -> Config:
    server = copy.deepcopy(config.server)
    server["transcription"].update(transcription_overrides)
    return Config(public=config.public, server=server)


class TestAConfirmedAnalysisIsTranscribed:
    def test_every_word_is_persisted_with_its_own_start_and_end(
        self, analyze, drain, clean_database, transcription
    ):
        _source_video_id, analysis_id = analyze()

        drain()

        [chunk] = _chunks(clean_database, analysis_id)
        assert chunk.words == [
            {"text": word.text, "start": word.start, "end": word.end}
            for word in transcription.words
        ]

    def test_the_stage_reads_analyzing_while_the_job_is_queued_and_ready_once_done(
        self, analyze, client, drain, config
    ):
        source_video_id, _analysis_id = analyze()

        queued = client.get(f"/source-videos/{source_video_id}").json()
        drain()
        done = client.get(f"/source-videos/{source_video_id}").json()

        assert (queued["stage"], queued["stage_label"]) == (
            "analyzing",
            config.public["stages"]["analyzing"],
        )
        assert done["stage"] == "ready"

    def test_the_audio_is_encoded_with_the_configured_settings(self, analyze, drain, media, config):
        analyze()

        drain()

        [extracted] = media.extracted
        assert (extracted["sample_rate_hz"], extracted["channels"], extracted["bitrate_bps"]) == (
            config.setting("transcription", "encode_sample_rate_hz"),
            config.setting("transcription", "encode_channels"),
            config.setting("transcription", "encode_bitrate_bps"),
        )


class TestStageConfigCompletenessWithAnalysis:
    def test_every_stage_reachable_with_an_analysis_job_has_configured_copy(self, config):
        from vidrezo.domain.jobs import JobStatus
        from vidrezo.domain.source_video import LatestJob, stage_for

        statuses = [None, *list(JobStatus)]
        reachable = {
            stage_for(
                latest_job=None if imported is None else LatestJob(status=imported),
                duration_seconds=duration,
                receive_failed_reason=reason,
                latest_analysis_job=None if analysed is None else LatestJob(status=analysed),
            )
            for imported in statuses
            for analysed in statuses
            for duration in (None, 10.0)
            for reason in (None, "too long")
        }

        assert reachable <= set(config.public["stages"])
        assert "analyzing" in reachable


class TestSourceLanguage:
    def test_the_detected_language_is_stored_on_the_source_video(
        self, analyze, client, drain, transcription
    ):
        transcription.detected_language = "ru"
        source_video_id, _analysis_id = analyze()
        assert client.get(f"/source-videos/{source_video_id}").json()["language"] is None

        drain()

        assert client.get(f"/source-videos/{source_video_id}").json()["language"] == "ru"

    def test_the_creator_can_override_it_and_the_override_reads_back(self, analyze, client, drain):
        source_video_id, _analysis_id = analyze()
        drain()

        response = client.patch(f"/source-videos/{source_video_id}", json={"language": "en"})

        assert response.status_code == 200
        assert client.get(f"/source-videos/{source_video_id}").json()["language"] == "en"

    def test_an_override_made_first_is_the_hint_and_detection_never_overwrites_it(
        self, analyze, client, drain, transcription
    ):
        transcription.detected_language = "pt"
        source_video_id, _analysis_id = analyze()
        client.patch(f"/source-videos/{source_video_id}", json={"language": "en"})

        drain()

        assert [call["language_hint"] for call in transcription.calls] == ["en"]
        assert client.get(f"/source-videos/{source_video_id}").json()["language"] == "en"

    def test_the_language_detected_on_the_first_chunk_is_the_hint_for_the_rest(
        self, analyze, drain, transcription
    ):
        transcription.detected_language = "ru"
        analyze(duration_seconds=FIFTY_FIVE_MINUTES)

        drain()

        assert [call["language_hint"] for call in transcription.calls] == [None, "ru"]

    def test_a_language_the_ui_does_not_offer_is_refused(self, analyze, client, config):
        source_video_id, _analysis_id = analyze()

        response = client.patch(f"/source-videos/{source_video_id}", json={"language": "xx"})

        assert response.status_code == 422
        assert (
            response.json()["detail"]
            == (config.public["copy"]["source_video_language"]["unsupported"])
        )

    def test_another_account_cannot_override_it(
        self, analyze, second_client, make_account, sign_in_token
    ):
        source_video_id, _analysis_id = analyze()
        make_account("other@example.com")
        second_client.post("/auth/session", json={"token": sign_in_token("other@example.com")})

        response = second_client.patch(f"/source-videos/{source_video_id}", json={"language": "en"})

        assert response.status_code == 404


class TestDerivedChunkThreshold:
    """F8: derived from the vendor byte cap and the encode bitrate, never a literal."""

    def test_the_threshold_is_the_byte_cap_over_the_bitrate_less_the_margin(self, config):
        cap = config.setting("transcription", "vendor_byte_cap_bytes")
        bytes_per_second = config.setting("transcription", "encode_bitrate_bps") / 8
        margin = config.setting("transcription", "chunk_threshold_margin_ratio")

        threshold = chunk_threshold_seconds(config)

        assert threshold * bytes_per_second <= cap * (1 - margin)
        assert (threshold + 1) * bytes_per_second > cap * (1 - margin)

    def test_changing_the_encode_or_the_vendor_cap_moves_the_threshold(self, config):
        base = chunk_threshold_seconds(config)
        bitrate = config.setting("transcription", "encode_bitrate_bps")
        cap = config.setting("transcription", "vendor_byte_cap_bytes")

        assert chunk_threshold_seconds(_with_server(config, encode_bitrate_bps=bitrate * 2)) < base
        assert chunk_threshold_seconds(_with_server(config, vendor_byte_cap_bytes=cap * 4)) > base

    def test_a_55_minute_source_chunks(self, analyze, drain, clean_database, transcription):
        _source_video_id, analysis_id = analyze(duration_seconds=FIFTY_FIVE_MINUTES)

        drain()

        chunks = _chunks(clean_database, analysis_id)
        assert len(chunks) == 2
        assert len(transcription.calls) == 2
        assert chunks[-1].end_seconds == FIFTY_FIVE_MINUTES

    def test_no_chunk_sent_to_the_vendor_exceeds_its_byte_cap(self, analyze, drain, media, config):
        analyze(duration_seconds=3 * 3600)

        drain()

        cap = config.setting("transcription", "vendor_byte_cap_bytes")
        assert len(media.extracted) > 1
        for extracted in media.extracted:
            assert extracted["duration_seconds"] * extracted["bitrate_bps"] / 8 < cap

    def test_later_chunks_carry_times_absolute_to_the_source_video(
        self, analyze, drain, clean_database, transcription
    ):
        _source_video_id, analysis_id = analyze(duration_seconds=FIFTY_FIVE_MINUTES)

        drain()

        second = _chunks(clean_database, analysis_id)[1]
        assert second.start_seconds > 0
        assert second.words[0]["start"] == second.start_seconds + transcription.words[0].start


class TestChunkOverlap:
    """F9: overlap >= the length-window maximum, or a Clip across a seam is unfindable."""

    def test_the_configured_overlap_covers_the_longest_clip_the_product_allows(self, config):
        overlap = config.setting("transcription", "chunk_overlap_seconds")

        assert overlap >= config.setting("analysis", "absolute_hi_seconds")
        assert overlap >= max(
            preset["hi_seconds"] for preset in config.public["analysis"]["presets"].values()
        )

    def test_every_seam_of_the_longest_source_overlaps_by_at_least_that_much(self, config):
        windows = plan_chunks(
            config=config,
            duration_seconds=config.setting("source_video", "max_duration_seconds"),
        )

        assert len(windows) > 1
        for (_start, previous_end), (next_start, _end) in zip(windows, windows[1:], strict=False):
            assert previous_end - next_start >= config.setting("analysis", "absolute_hi_seconds")


class TestTranscriptRetention:
    def test_each_chunk_carries_its_own_expiry_from_the_accounts_retention(
        self, analyze, drain, clean_database, clock
    ):
        _source_video_id, analysis_id = analyze()
        with clean_database.connection() as conn:
            conn.execute("UPDATE account SET source_video_retention_days = 3")

        drain()

        [chunk] = _chunks(clean_database, analysis_id)
        assert chunk.expires_at == clock.now() + timedelta(days=3)


class TestARetrySkipsPaidTranscription:
    """ADR 0001: a failed Analysis's transcript is kept so the retry skips paid work —
    per chunk, so a failure on the second chunk does not re-buy the first."""

    def test_the_retry_calls_the_vendor_only_for_the_chunk_that_failed(
        self, analyze, client, drain, clean_database, transcription, clock
    ):
        transcription.fail_on_calls = {2}
        source_video_id, analysis_id = analyze(duration_seconds=FIFTY_FIVE_MINUTES)
        drain()
        assert len(_chunks(clean_database, analysis_id)) == 1

        clock.advance(1)
        # KAN-96: the retry is a new Analysis; it inherits the failed one's paid chunks.
        retry_id = UUID(_confirm(client, source_video_id).json()["analysis_id"])
        drain()

        starts = [call["chunk_start"] for call in transcription.calls]
        assert starts[0] == 0.0
        assert starts[1] == starts[2] > 0  # attempt 1 failed it; attempt 2 retried only it
        assert len(starts) == 3
        assert len(_chunks(clean_database, retry_id)) == 2

    def test_each_attempt_records_what_it_spent_on_the_vendor(
        self, analyze, client, drain, clean_database, transcription, clock
    ):
        transcription.fail_on_calls = {2}
        source_video_id, _analysis_id = analyze(duration_seconds=FIFTY_FIVE_MINUTES)
        drain()
        clock.advance(1)
        _confirm(client, source_video_id)
        drain()

        per_chunk = transcription.vendor_cost_microcents
        assert _analysis_jobs(clean_database) == [
            ("failed", 1, per_chunk),
            ("succeeded", 2, per_chunk),
        ]

    def test_a_changed_chunk_plan_discards_the_stale_chunks_rather_than_leave_a_gap(
        self, analyze, client, drain, clean_database, transcription, clock, config
    ):
        transcription.fail_on_calls = {2}
        source_video_id, _analysis_id = analyze(duration_seconds=FIFTY_FIVE_MINUTES)
        drain()
        # The operator raises the byte cap between attempts: 55 minutes is now one chunk.
        config.server["transcription"]["vendor_byte_cap_bytes"] *= 4

        clock.advance(1)
        retry_id = UUID(_confirm(client, source_video_id).json()["analysis_id"])  # KAN-96
        drain()

        [chunk] = _chunks(clean_database, retry_id)
        assert (chunk.start_seconds, chunk.end_seconds) == (0.0, FIFTY_FIVE_MINUTES)

    def test_the_job_keeps_its_queue_message_invisible_across_every_chunk(
        self, analyze, drain, queue, transcription, segmentation
    ):
        analyze(duration_seconds=FIFTY_FIVE_MINUTES)
        before = len(queue.visibility_extensions)

        drain()

        # One extension when the runner claims the Job, then one per transcription
        # chunk, then one per Segmentation call (KAN-94 repair cycle 1 -- Segmentation
        # runs once per transcript chunk too, right after the transcription loop, on
        # the same message delivery; critic is off by default here, so it adds none).
        assert len(queue.visibility_extensions) - before == (
            1 + len(transcription.calls) + len(segmentation.calls)
        )

    def test_a_sub_cent_vendor_cost_is_recorded_not_rounded_away(
        self, analyze, drain, clean_database, transcription
    ):
        transcription.vendor_cost_microcents = 4_500  # $0.0045 — under one cent
        analyze()

        drain()

        [(_status, _attempt, microcents)] = _analysis_jobs(clean_database)
        assert microcents == 4_500


def _recording_client(base_url: str, body: dict, seen: list[httpx.Request]) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=body)

    return httpx.Client(base_url=base_url, transport=httpx.MockTransport(handler))


DEEPINFRA_BODY = {
    "text": "hello there",
    "language": "en",
    "duration": 1.2,
    "words": [
        {"text": "hello", "start": 0.0, "end": 0.5},
        {"text": "there", "start": 0.5, "end": 1.2},
    ],
    "inference_status": {"cost": 0.000009},
}
GROQ_BODY = {
    "text": "hello there",
    "language": "en",
    "duration": 36.0,
    "words": [
        {"word": "hello", "start": 0.0, "end": 0.5},
        {"word": "there", "start": 0.5, "end": 1.2},
    ],
}


def _form_fields(request: httpx.Request) -> str:
    return request.content.decode("latin-1")


class TestTheAdapterSpeaksEachVendorFromConfigAlone:
    """AC: a Groq swap is a config change — the same class, driven by the other profile."""

    def test_deepinfra_gets_its_native_fields_and_its_words_normalise(self, config):
        profile = vendor_profile_from_config(config, "deepinfra")
        seen: list[httpx.Request] = []
        adapter = HttpTranscription(
            profile=profile,
            api_key="k",
            client=_recording_client(profile.base_url, DEEPINFRA_BODY, seen),
        )

        result = adapter.transcribe(
            audio=b"mp3", audio_duration_seconds=1.2, language_hint="en", prompt=None
        )

        [request] = seen
        assert str(request.url) == "https://api.deepinfra.com/v1/inference/openai/whisper-large-v3"
        assert 'name="audio"' in _form_fields(request)
        assert 'name="task"' in _form_fields(request)
        assert [(w.text, w.start, w.end) for w in result.words] == [
            ("hello", 0.0, 0.5),
            ("there", 0.5, 1.2),
        ]
        assert (result.vendor_cost_microcents, result.cost_source) == (9, "vendor")

    def test_groq_gets_the_openai_shape_from_the_same_class(self, config):
        profile = vendor_profile_from_config(config, "groq")
        seen: list[httpx.Request] = []
        adapter = HttpTranscription(
            profile=profile,
            api_key="k",
            client=_recording_client(profile.base_url, GROQ_BODY, seen),
        )

        result = adapter.transcribe(
            audio=b"mp3", audio_duration_seconds=1.2, language_hint=None, prompt=None
        )

        [request] = seen
        fields = _form_fields(request)
        assert str(request.url) == "https://api.groq.com/openai/v1/audio/transcriptions"
        assert 'name="file"' in fields
        assert 'name="model"' in fields and "whisper-large-v3" in fields
        assert "verbose_json" in fields
        assert [w.text for w in result.words] == ["hello", "there"]
        # Groq reports no cost: 36 s at the configured $0.111/hour.
        assert result.cost_source == "config_rate"
        assert result.vendor_cost_microcents == round(11.1 * 10_000 * 36 / 3600)

    def test_a_language_name_normalises_to_its_code_and_an_unknown_one_to_the_hint(
        self, config
    ):
        profile = vendor_profile_from_config(config, "groq")

        def language_for(reported: str, hint: str | None) -> str:
            body = {**GROQ_BODY, "language": reported}
            adapter = HttpTranscription(
                profile=profile, api_key="k", client=_recording_client(profile.base_url, body, [])
            )
            return adapter.transcribe(
                audio=b"mp3", audio_duration_seconds=1.2, language_hint=hint, prompt=None
            ).language

        assert language_for("English", None) == "en"
        assert language_for("ru", None) == "ru"
        assert language_for("klingon", None) == ""
        assert language_for("klingon", "de") == "de"

    def test_with_no_reported_cost_or_duration_the_audio_length_prices_the_chunk(self, config):
        profile = vendor_profile_from_config(config, "groq")
        body = {key: value for key, value in GROQ_BODY.items() if key != "duration"}
        adapter = HttpTranscription(
            profile=profile, api_key="k", client=_recording_client(profile.base_url, body, [])
        )

        result = adapter.transcribe(
            audio=b"mp3", audio_duration_seconds=3600, language_hint=None, prompt=None
        )

        assert (result.vendor_cost_microcents, result.cost_source) == (111_000, "config_rate")

    def test_the_worker_builds_whichever_vendor_config_names(self, config, monkeypatch):
        monkeypatch.setenv("VIDREZO_GROQ_API_KEY", "groq-key")

        adapter = build_transcription(_with_server(config, active_vendor="groq"))

        assert adapter.profile == vendor_profile_from_config(config, "groq")
        assert str(adapter.client.base_url).rstrip("/") == "https://api.groq.com"
        assert adapter.api_key == "groq-key"

    def test_a_missing_api_key_fails_the_call_instead_of_sending_it_unauthenticated(self, config):
        profile = vendor_profile_from_config(config, "deepinfra")
        seen: list[httpx.Request] = []
        adapter = HttpTranscription(
            profile=profile,
            api_key="",
            client=_recording_client(profile.base_url, DEEPINFRA_BODY, seen),
        )

        with pytest.raises(RuntimeError, match=profile.api_key_env):
            adapter.transcribe(
                audio=b"mp3", audio_duration_seconds=1.2, language_hint=None, prompt=None
            )
        assert seen == []


class TestTheAdapterCannotReachABatchApi:
    """Zero Data Retention: Batch/bulk APIs keep audio on disk. Proven, not conventional."""

    @pytest.mark.parametrize("vendor", ["deepinfra", "groq"])
    def test_every_request_a_configured_vendor_gets_is_its_per_request_path(self, config, vendor):
        profile = vendor_profile_from_config(config, vendor)
        body = DEEPINFRA_BODY if vendor == "deepinfra" else GROQ_BODY
        seen: list[httpx.Request] = []
        adapter = HttpTranscription(
            profile=profile, api_key="k", client=_recording_client(profile.base_url, body, seen)
        )

        adapter.transcribe(
            audio=b"mp3", audio_duration_seconds=1.2, language_hint=None, prompt=None
        )

        assert [request.url.path for request in seen] == [profile.path]
        assert not any("batch" in request.url.path for request in seen)

    @pytest.mark.parametrize("path", [*BATCH_API_PATH_PREFIXES, "/v2/some/batch/audio"])
    def test_a_profile_pointing_at_a_batch_path_is_refused_before_any_request(self, config, path):
        server = copy.deepcopy(config.server)
        server["transcription"]["vendors"]["deepinfra"]["path"] = path

        with pytest.raises(BatchApiRefused):
            vendor_profile_from_config(Config(public=config.public, server=server), "deepinfra")


class TestLanguageConfigContract:
    def test_serves_the_language_options_and_copy_but_no_transcription_tunables(self, client):
        body = client.get("/config").json()

        assert body["source_video_language"]["options"]["ru"]
        assert body["copy"]["source_video_language"]["label"]
        assert "transcription" not in json.dumps(body)
