"""KAN-98: the review screen's API -- Keep/Skip, the guided suggestion, and in-place
preview off one proxy per Source Video (ADR 0005)."""

import io
import subprocess
import sys
import time

import pytest

from tests.test_segmentation import _spaced_candidate_words
from tests.test_transcription import _ready_source_video
from vidrezo.ports.blob_store import S3BlobStore
from vidrezo.ports.media import FfmpegMedia, PreviewProxyFailed, PreviewProxySpec
from vidrezo.ports.segmentation import RawCandidate, SegmentationResult

SOURCE_SECONDS = 1200


def _script_candidates(transcription, segmentation, count: int) -> None:
    words, quotes = _spaced_candidate_words(count)
    transcription.words = words
    segmentation.responses = [
        SegmentationResult(
            candidates=[
                RawCandidate(
                    start_idx=line_idx,
                    end_idx=line_idx,
                    title=f"title {line_idx}",
                    start_quote=start_quote,
                    end_quote=end_quote,
                    reason=f"reason {line_idx}",
                    score=90 - line_idx,
                )
                for line_idx, start_quote, end_quote in quotes
            ]
        )
    ]


def _confirm(client, source_video_id: str, *, candidate_count: int = 5):
    body = {
        "preset": "standard",
        "lo_seconds": 30,
        "hi_seconds": 180,
        "candidate_count": candidate_count,
    }
    response = client.post(f"/source-videos/{source_video_id}/analysis/confirm", json=body)
    assert response.status_code == 201
    return response.json()["analysis_id"]


@pytest.fixture
def reviewable(client, sign_in_as, grant_credits, blob_store, media, drain, transcription,
               segmentation):
    """A signed-in creator's drained Analysis with `count` Candidates. Returns
    (source_video_id, analysis_id)."""

    def run(count: int = 5, *, drain_it: bool = True) -> tuple[str, str]:
        _script_candidates(transcription, segmentation, count)
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _ready_source_video(
            client, blob_store, media, drain, duration_seconds=SOURCE_SECONDS
        )
        analysis_id = _confirm(client, source_video_id)
        if drain_it:
            drain()
        return source_video_id, analysis_id

    return run


def _read(client, source_video_id: str, analysis_id: str) -> dict:
    response = client.get(f"/source-videos/{source_video_id}/analysis/{analysis_id}/candidates")
    assert response.status_code == 200
    return response.json()


def _proxy_keys(blob_store) -> list[str]:
    return [key for key in blob_store.objects if key.startswith("preview-proxies/")]


def _set_state(client, source_video_id: str, analysis_id: str, candidate_id: str, state: str):
    return client.patch(
        f"/source-videos/{source_video_id}/analysis/{analysis_id}/candidates/{candidate_id}",
        json={"state": state},
    )


def _sign_in_other(second_client, make_account, sign_in_token) -> None:
    make_account("other@example.com")
    response = second_client.post(
        "/auth/session", json={"token": sign_in_token("other@example.com")}
    )
    assert response.status_code == 200


class TestKeepAndSkipPersist:
    def test_keep_and_skip_survive_a_fresh_read(self, reviewable, client):
        source_video_id, analysis_id = reviewable()
        first, second, *_ = _read(client, source_video_id, analysis_id)["candidates"]

        kept = _set_state(client, source_video_id, analysis_id, first["id"], "kept")
        skipped = _set_state(client, source_video_id, analysis_id, second["id"], "rejected")

        assert kept.status_code == 200
        assert kept.json()["state"] == "kept"
        assert skipped.json()["state"] == "rejected"
        read = _read(client, source_video_id, analysis_id)
        states = {c["id"]: c["state"] for c in read["candidates"]}
        assert states[first["id"]] == "kept"
        assert states[second["id"]] == "rejected"
        assert list(states.values()).count("proposed") == 3

    def test_a_decision_can_be_changed(self, reviewable, client):
        source_video_id, analysis_id = reviewable()
        [first, *_] = _read(client, source_video_id, analysis_id)["candidates"]

        _set_state(client, source_video_id, analysis_id, first["id"], "kept")
        _set_state(client, source_video_id, analysis_id, first["id"], "rejected")

        [first_again, *_] = _read(client, source_video_id, analysis_id)["candidates"]
        assert first_again["state"] == "rejected"

    def test_an_unknown_state_is_refused(self, reviewable, client):
        source_video_id, analysis_id = reviewable()
        [first, *_] = _read(client, source_video_id, analysis_id)["candidates"]

        response = _set_state(client, source_video_id, analysis_id, first["id"], "loved")

        assert response.status_code == 422
        [first_again, *_] = _read(client, source_video_id, analysis_id)["candidates"]
        assert first_again["state"] == "proposed"

    def test_the_update_response_carries_no_score(self, reviewable, client):
        source_video_id, analysis_id = reviewable()
        [first, *_] = _read(client, source_video_id, analysis_id)["candidates"]

        response = _set_state(client, source_video_id, analysis_id, first["id"], "kept")

        assert '"score"' not in response.text


class TestNoAccountReachesAnothersCandidate:
    def test_another_account_cannot_keep_or_skip_this_candidate(
        self, reviewable, client, second_client, make_account, sign_in_token
    ):
        source_video_id, analysis_id = reviewable()
        [first, *_] = _read(client, source_video_id, analysis_id)["candidates"]
        _sign_in_other(second_client, make_account, sign_in_token)

        response = _set_state(second_client, source_video_id, analysis_id, first["id"], "kept")

        assert response.status_code == 404
        [first_again, *_] = _read(client, source_video_id, analysis_id)["candidates"]
        assert first_again["state"] == "proposed"

    def test_a_candidate_cannot_be_reached_through_another_analysis(
        self, reviewable, client, drain
    ):
        source_video_id, analysis_id = reviewable()
        [first, *_] = _read(client, source_video_id, analysis_id)["candidates"]
        other_analysis_id = _confirm(client, source_video_id, candidate_count=10)
        drain()

        response = _set_state(client, source_video_id, other_analysis_id, first["id"], "kept")

        assert response.status_code == 404

    def test_another_account_never_sees_the_preview_url(
        self, reviewable, client, second_client, make_account, sign_in_token, blob_store,
        media, drain
    ):
        source_video_id, analysis_id = reviewable()
        _sign_in_other(second_client, make_account, sign_in_token)
        others_source_video_id = _ready_source_video(
            second_client, blob_store, media, drain, duration_seconds=SOURCE_SECONDS
        )

        direct = second_client.get(
            f"/source-videos/{source_video_id}/analysis/{analysis_id}/candidates"
        )
        paired = second_client.get(
            f"/source-videos/{others_source_video_id}/analysis/{analysis_id}/candidates"
        )

        preview_url = _read(client, source_video_id, analysis_id)["preview"]["url"]
        for response in (direct, paired):
            assert response.status_code == 404
            assert preview_url not in response.text
            assert "preview" not in response.json()


class TestGuidedSuggestion:
    def test_a_fresh_review_suggests_keeping_the_configured_top_n(
        self, reviewable, client, config
    ):
        source_video_id, analysis_id = reviewable(5)

        body = _read(client, source_video_id, analysis_id)

        count = config.public["review"]["suggestion_count"]
        assert body["suggestion"]["count"] == count
        assert body["suggestion"]["candidate_ids"] == [
            c["id"] for c in body["candidates"][:count]
        ]

    def test_the_suggestion_never_exceeds_what_came_back(self, reviewable, client, config):
        assert config.public["review"]["suggestion_count"] > 2
        source_video_id, analysis_id = reviewable(2)

        body = _read(client, source_video_id, analysis_id)

        assert body["suggestion"]["count"] == 2
        assert len(body["suggestion"]["candidate_ids"]) == 2

    def test_the_guided_state_ends_once_the_creator_decides_anything(self, reviewable, client):
        source_video_id, analysis_id = reviewable(5)
        last = _read(client, source_video_id, analysis_id)["candidates"][-1]

        _set_state(client, source_video_id, analysis_id, last["id"], "rejected")

        assert _read(client, source_video_id, analysis_id)["suggestion"] is None

    def test_undoing_back_to_all_proposed_brings_the_suggestion_back(self, reviewable, client):
        source_video_id, analysis_id = reviewable(5)
        original = _read(client, source_video_id, analysis_id)["suggestion"]
        last = _read(client, source_video_id, analysis_id)["candidates"][-1]

        _set_state(client, source_video_id, analysis_id, last["id"], "kept")
        _set_state(client, source_video_id, analysis_id, last["id"], "proposed")

        assert _read(client, source_video_id, analysis_id)["suggestion"] == original

    def test_the_suggestion_does_not_wait_for_the_proxy(
        self, reviewable, client, media, drain, config
    ):
        ids: list[str] = []
        seen = []
        media.on_preview_wait = lambda: seen.append(_read(client, *ids))
        ids.extend(reviewable(5, drain_it=False))

        drain()

        [mid_analysis] = seen
        assert mid_analysis["state"] == "confirmed"
        assert mid_analysis["preview"]["status"] == "pending"
        assert mid_analysis["suggestion"]["count"] == config.public["review"]["suggestion_count"]

    def test_accepting_the_suggestion_keeps_exactly_those_candidates(self, reviewable, client):
        source_video_id, analysis_id = reviewable(5)
        suggestion = _read(client, source_video_id, analysis_id)["suggestion"]

        for candidate_id in suggestion["candidate_ids"]:
            _set_state(client, source_video_id, analysis_id, candidate_id, "kept")

        kept = [
            c["id"]
            for c in _read(client, source_video_id, analysis_id)["candidates"]
            if c["state"] == "kept"
        ]
        assert kept == suggestion["candidate_ids"]


class TestPreviewProxy:
    def test_the_analysis_emits_one_proxy_at_the_configured_spec_and_candidates_play_it(
        self, reviewable, client, media, blob_store, config
    ):
        source_video_id, analysis_id = reviewable()

        body = _read(client, source_video_id, analysis_id)

        [call] = media.preview_proxy_calls
        spec = config.setting("preview")
        assert (call["width"], call["height"]) == (spec["width"], spec["height"]) == (854, 480)
        assert call["gop_seconds"] == spec["gop_seconds"]
        assert call["max_encode_seconds"] == (
            spec["max_encode_floor_seconds"]
            + SOURCE_SECONDS * spec["max_encode_seconds_per_source_second"]
        )
        [proxy_key] = _proxy_keys(blob_store)
        assert blob_store.content_types[proxy_key] == "video/mp4"
        assert body["preview"]["status"] == "ready"
        assert body["preview"]["url"] == blob_store.signed_download_url(
            proxy_key, expires_in=spec["url_expires_in_seconds"]
        )

    def test_every_analysis_of_one_source_video_shares_its_proxy(
        self, reviewable, client, media, drain
    ):
        source_video_id, first_analysis_id = reviewable()
        second_analysis_id = _confirm(client, source_video_id, candidate_count=10)
        drain()

        first = _read(client, source_video_id, first_analysis_id)["preview"]
        second = _read(client, source_video_id, second_analysis_id)["preview"]

        assert len(media.preview_proxy_calls) == 1
        assert first == second

    def test_preview_is_pending_while_the_analysis_runs(self, reviewable, client, config):
        source_video_id, analysis_id = reviewable(drain_it=False)

        preview = _read(client, source_video_id, analysis_id)["preview"]

        assert preview == {
            "status": "pending",
            "url": None,
            "note": config.public["copy"]["review"]["preview_pending"],
        }

    @pytest.mark.parametrize("failure", ["start", "encode"])
    def test_a_proxy_that_fails_does_not_fail_the_analysis_and_keep_still_works(
        self, reviewable, client, media, config, failure
    ):
        if failure == "start":
            media.preview_proxy_start_fails = True
        else:
            media.preview_proxy_encode_fails = True
        source_video_id, analysis_id = reviewable()

        body = _read(client, source_video_id, analysis_id)

        assert body["state"] == "succeeded"
        assert body["preview"] == {
            "status": "unavailable",
            "url": None,
            "note": config.public["copy"]["review"]["preview_unavailable"],
        }
        [first, *_] = body["candidates"]
        kept = _set_state(client, source_video_id, analysis_id, first["id"], "kept")
        assert kept.status_code == 200
        assert client.get(f"/source-videos/{source_video_id}").json()["stage"] == "ready"

    def test_an_analysis_that_dies_abandons_its_encode_and_the_retry_makes_a_proxy(
        self, reviewable, client, media, transcription, drain
    ):
        transcription.fail_on_calls = {1}
        source_video_id, analysis_id = reviewable()
        assert _read(client, source_video_id, analysis_id)["state"] == "failed"
        assert media.preview_proxy_abandoned == 1

        retried = client.post(f"/source-videos/{source_video_id}/analysis/{analysis_id}/retry")
        drain()

        preview = _read(client, source_video_id, retried.json()["analysis_id"])["preview"]
        assert preview["status"] == "ready"

    def test_a_heartbeat_failure_while_awaiting_the_encode_is_not_swallowed(
        self, reviewable, client, media, queue, blob_store
    ):
        def sqs_starts_refusing():
            queue.extend_visibility_raises = True

        media.on_preview_wait = sqs_starts_refusing
        media.preview_proxy_heartbeats = 1

        source_video_id, analysis_id = reviewable()

        assert len(queue.dead_lettered) == 1
        assert media.preview_proxy_abandoned == 1
        assert _proxy_keys(blob_store) == []
        assert _read(client, source_video_id, analysis_id)["preview"]["status"] == "unavailable"

    def test_an_analysis_that_finishes_second_never_replaces_the_recorded_proxy(
        self, reviewable, client, media, blob_store, drain
    ):
        source_video_id, first_analysis_id = reviewable(drain_it=False)
        second = []

        def a_second_analysis_runs_to_completion_meanwhile():
            if not second:
                second.append(_confirm(client, source_video_id, candidate_count=10))
                drain()

        media.on_preview_wait = a_second_analysis_runs_to_completion_meanwhile
        drain()
        [second_analysis_id] = second

        first = _read(client, source_video_id, first_analysis_id)["preview"]
        second = _read(client, source_video_id, second_analysis_id)["preview"]
        assert len(media.preview_proxy_calls) == 2
        [proxy_key] = _proxy_keys(blob_store)
        assert first == second
        assert first["url"].startswith(f"https://fake-s3/{proxy_key}?")


class TestCaptionPreviewInputs:
    def test_each_candidate_carries_its_own_word_timestamps(self, reviewable, client):
        source_video_id, analysis_id = reviewable(3)

        candidates = _read(client, source_video_id, analysis_id)["candidates"]

        for candidate in candidates:
            words = candidate["words"]
            assert words, candidate["id"]
            assert all(
                candidate["start_seconds"] <= w["start"] and w["end"] <= candidate["end_seconds"]
                for w in words
            )
            assert [w["start"] for w in words] == sorted(w["start"] for w in words)
        first_words = {w["text"] for w in candidates[0]["words"]}
        assert all(text.startswith("seg0") for text in first_words)

    def test_config_serves_the_three_caption_style_token_sets(self, client):
        body = client.get("/config").json()

        styles = body["caption_styles"]
        assert set(styles) == {"plain", "highlight", "boxed"}
        for tokens in styles.values():
            assert {"font_family", "font_size_ratio", "position", "text_color",
                    "highlight_mode", "words_per_line", "line_height", "box_padding_y_em",
                    "box_padding_x_em", "box_radius_em"} <= set(tokens)
        assert set(body["copy"]["review"]["caption_style_labels"]) == set(styles)


class TestReviewConfigContract:
    def test_the_suggestion_count_and_review_copy_are_served(self, client):
        body = client.get("/config").json()

        assert isinstance(body["review"]["suggestion_count"], int)
        copy = body["copy"]["review"]
        for key in ("suggestion_title", "suggestion_cta", "keep", "skip", "play",
                    "caption_preview_toggle", "adjust", "preview_unavailable",
                    "preview_pending", "rerun_placeholder"):
            assert copy[key], key

    def test_preview_encode_tunables_stay_server_side(self, client):
        body = client.get("/config").json()

        assert "preview" not in body



class TestProxyUploadIsTyped:
    def test_s3_put_sends_the_content_type_a_browser_needs_to_play_it(self):
        calls = []

        class _StubS3Client:
            def upload_fileobj(self, Fileobj, Bucket, Key, ExtraArgs=None, **kwargs):
                calls.append(ExtraArgs)

        store = S3BlobStore(client=_StubS3Client(), bucket="vidrezo-test-bucket")

        store.put("preview-proxies/x.mp4", io.BytesIO(b"mp4"), content_type="video/mp4")
        store.put("source-videos/x/import", io.BytesIO(b"raw"))

        assert calls == [{"ContentType": "video/mp4"}, None]


class TestFfmpegProxyEncodeBound:
    """The bound limits a running encode; an encode that already finished is done, however
    long transcription and segmentation took before the handler came to collect it."""

    def _spec(self, max_encode_seconds: float) -> PreviewProxySpec:
        return PreviewProxySpec(854, 480, 800_000, 96_000, 2, "veryfast", 2, 2.0, 30,
                                max_encode_seconds)

    def _media(self, monkeypatch, script: str) -> FfmpegMedia:
        real_popen = subprocess.Popen

        def encode_stand_in(args, **kwargs):
            with open(args[-1], "wb") as output:
                output.write(b"proxy")
            return real_popen([sys.executable, "-c", script], **kwargs)

        monkeypatch.setattr("vidrezo.ports.media.subprocess.Popen", encode_stand_in)

        class _Signer:
            def signed_download_url(self, key, *, expires_in):
                return key

        return FfmpegMedia(blob_store=_Signer(), preview_poll_seconds=0.01)

    def test_an_encode_that_finished_before_the_deadline_is_collected_after_it(
        self, monkeypatch
    ):
        encode = self._media(monkeypatch, "pass").start_preview_proxy(
            "source", spec=self._spec(0.05)
        )
        encode.process.wait()
        time.sleep(0.1)

        encode.wait(heartbeat=lambda: None)

        with encode.open() as output:
            assert output.read() == b"proxy"
        encode.cancel()

    def test_an_encode_still_running_at_the_deadline_is_killed_and_failed(self, monkeypatch):
        encode = self._media(monkeypatch, "import time; time.sleep(30)").start_preview_proxy(
            "source", spec=self._spec(0.05)
        )

        with pytest.raises(PreviewProxyFailed):
            encode.wait(heartbeat=lambda: None)

        assert encode.process.poll() is not None
        encode.cancel()
