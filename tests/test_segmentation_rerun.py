"""KAN-105: the free, bounded Segmentation Re-run -- a Job kind that replaces the undecided
proposed set from the cached transcript and never touches a kept or rejected Candidate."""

from concurrent.futures import ThreadPoolExecutor

import pytest

from tests.test_admin import _ledger, admin  # noqa: F401 -- `admin` is a fixture
from tests.test_segmentation import _spaced_candidate_words
from tests.test_transcription import _ready_source_video
from vidrezo.ports.segmentation import RawCandidate, SegmentationResult

SOURCE_SECONDS = 2400
SEGMENTS = 10
STANDARD = {"preset": "standard", "lo_seconds": 30, "hi_seconds": 180}
SHORT = {"preset": "short", "lo_seconds": 15, "hi_seconds": 60}


def _script(transcription, segmentation, *runs: list[int]) -> None:
    """One transcript of SEGMENTS well-separated segments; each Segmentation call (one per
    run, the last repeating) proposes the listed segments."""
    words, quotes = _spaced_candidate_words(SEGMENTS)
    transcription.words = words
    segmentation.responses = [
        SegmentationResult(
            candidates=[
                RawCandidate(
                    start_idx=quotes[i][0],
                    end_idx=quotes[i][0],
                    title=f"title {i}",
                    start_quote=quotes[i][1],
                    end_quote=quotes[i][2],
                    reason=f"reason {i}",
                    score=90 - i,
                )
                for i in run
            ]
        )
        for run in runs
    ]


@pytest.fixture
def analysed(
    client, sign_in_as, grant_credits, blob_store, media, drain, transcription, segmentation
):
    """A creator's succeeded Analysis whose first set proposes `first`; later Segmentation
    calls propose `*reruns` in turn. Returns (account_id, source_video_id, analysis_id)."""

    def run(first=(0, 1, 2, 3, 4), *reruns):
        _script(transcription, segmentation, list(first), *[list(r) for r in reruns])
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _ready_source_video(
            client, blob_store, media, drain, duration_seconds=SOURCE_SECONDS
        )
        confirmed = client.post(
            f"/source-videos/{source_video_id}/analysis/confirm",
            json={**STANDARD, "candidate_count": 5},
        )
        assert confirmed.status_code == 201
        drain()
        return account_id, source_video_id, confirmed.json()["analysis_id"]

    return run


def _base(source_video_id: str, analysis_id: str) -> str:
    return f"/source-videos/{source_video_id}/analysis/{analysis_id}"


def _read(client, source_video_id: str, analysis_id: str) -> dict:
    response = client.get(f"{_base(source_video_id, analysis_id)}/candidates")
    assert response.status_code == 200
    return response.json()


def _rerun(client, source_video_id: str, analysis_id: str, window=None):
    return client.post(f"{_base(source_video_id, analysis_id)}/reruns", json=window or STANDARD)


def _decide(client, source_video_id: str, analysis_id: str, candidate_id: str, state: str):
    response = client.patch(
        f"{_base(source_video_id, analysis_id)}/candidates/{candidate_id}", json={"state": state}
    )
    assert response.status_code == 200


def _by_title(read: dict) -> dict[str, dict]:
    return {c["title"]: c for c in read["candidates"]}


class TestRerunReplacesOnlyTheUndecidedSet:
    def test_kept_and_rejected_candidates_survive_and_the_proposed_set_is_replaced(
        self, analysed, client, drain
    ):
        _acct, sv, analysis = analysed((0, 1, 2, 3, 4), (5, 6, 7))
        before = _by_title(_read(client, sv, analysis))
        _decide(client, sv, analysis, before["title 0"]["id"], "kept")
        _decide(client, sv, analysis, before["title 1"]["id"], "rejected")

        assert _rerun(client, sv, analysis).status_code == 201
        drain()

        after = _by_title(_read(client, sv, analysis))
        assert set(after) == {"title 0", "title 1", "title 5", "title 6", "title 7"}
        assert after["title 0"] == {**before["title 0"], "state": "kept"}
        assert after["title 1"] == {**before["title 1"], "state": "rejected"}
        assert {after[t]["state"] for t in ("title 5", "title 6", "title 7")} == {"proposed"}

    def test_a_candidate_undone_back_to_proposed_is_replaced(self, analysed, client, drain):
        _acct, sv, analysis = analysed((0, 1), (5,))
        first = _by_title(_read(client, sv, analysis))["title 0"]
        _decide(client, sv, analysis, first["id"], "kept")
        _decide(client, sv, analysis, first["id"], "proposed")

        _rerun(client, sv, analysis)
        drain()

        assert set(_by_title(_read(client, sv, analysis))) == {"title 5"}

    def test_a_new_candidate_overlapping_a_decided_one_is_not_proposed_again(
        self, analysed, client, drain
    ):
        _acct, sv, analysis = analysed((0, 1), (0, 1, 6))
        before = _by_title(_read(client, sv, analysis))
        _decide(client, sv, analysis, before["title 0"]["id"], "kept")

        _rerun(client, sv, analysis)
        drain()

        after = _read(client, sv, analysis)["candidates"]
        assert sorted(c["title"] for c in after) == ["title 0", "title 1", "title 6"]
        assert [c["title"] for c in after if c["state"] == "kept"] == ["title 0"]

    def test_a_fresh_all_proposed_set_brings_the_guided_suggestion_back(
        self, analysed, client, drain
    ):
        _acct, sv, analysis = analysed((0, 1, 2, 3, 4), (5, 6, 7, 8, 9))

        _rerun(client, sv, analysis)
        drain()

        read = _read(client, sv, analysis)
        top = [c["id"] for c in read["candidates"]][:3]
        assert read["suggestion"]["candidate_ids"] == top


class TestRerunIsFree:
    def test_it_reuses_the_cached_transcript_and_writes_no_ledger_entry(
        self, analysed, client, drain, transcription, segmentation, clean_database
    ):
        account_id, sv, analysis = analysed((0,), (5,))
        transcription_calls = len(transcription.calls)
        ledger = _ledger(clean_database, account_id)
        balance = client.get("/account").json()["balance"]

        _rerun(client, sv, analysis)
        drain()

        assert len(transcription.calls) == transcription_calls
        assert len(segmentation.calls) == 2
        assert _ledger(clean_database, account_id) == ledger
        assert client.get("/account").json()["balance"] == balance


class TestRerunIsAJob:
    def test_the_admin_sees_it_with_its_own_attempt_and_only_segmentation_cost(
        self,
        analysed,
        client,
        drain,
        second_client,
        admin,  # noqa: F811
        segmentation,
        transcription,
    ):
        _acct, sv, analysis = analysed((0,), (5,))
        segmentation.vendor_cost_microcents = 1_234
        transcription_calls = len(transcription.calls)

        _rerun(client, sv, analysis)
        drain()

        jobs = second_client.get("/admin/jobs").json()["jobs"]
        [job] = [j for j in jobs if j["kind"] == "segmentation_rerun"]
        [analysis_job] = [j for j in jobs if j["kind"] == "analysis"]
        assert job["status"] == "succeeded"
        assert job["attempt"] == 1
        assert job["vendor_cost_microcents"] == 1_234  # its one segment() call, nothing else
        assert len(transcription.calls) == transcription_calls
        assert job["source_video_id"] == sv
        assert job["analysis"]["id"] == analysis
        assert job["analysis"]["refundable"] is False
        assert analysis_job["analysis"]["refundable"] is True
        costs = second_client.get("/admin/job-costs").json()["jobs"]
        assert [c["kind"] for c in costs].count("segmentation_rerun") == 1

    def test_the_admin_can_retry_a_failed_re_run_as_a_new_attempt(
        self,
        analysed,
        client,
        drain,
        segmentation,
        second_client,
        admin,  # noqa: F811
    ):
        _acct, sv, analysis = analysed((0,), (5,))
        segmentation.fail_on_calls = {2}
        _rerun(client, sv, analysis)
        drain()
        [failed] = [
            j
            for j in second_client.get("/admin/jobs").json()["jobs"]
            if j["kind"] == "segmentation_rerun"
        ]

        retried = second_client.post(f"/admin/jobs/{failed['id']}/retry")
        drain()

        assert (failed["retryable"], retried.status_code) == (True, 201)
        assert retried.json()["attempt"] == 2
        assert set(_by_title(_read(client, sv, analysis))) == {"title 5"}
        assert _read(client, sv, analysis)["rerun"]["used"] == 1

    def test_the_creator_sees_how_many_re_runs_this_analysis_has_used(
        self, analysed, client, drain, config
    ):
        _acct, sv, analysis = analysed((0,), (5,))
        limit = config.setting("analysis", "max_segmentation_reruns")

        fresh = _read(client, sv, analysis)["rerun"]
        _rerun(client, sv, analysis)
        drain()
        used = _read(client, sv, analysis)["rerun"]

        assert (fresh["used"], fresh["limit"], fresh["available"]) == (0, limit, True)
        assert (used["used"], used["remaining"]) == (1, limit - 1)

    def test_an_in_flight_re_run_holds_the_source_video_stage(self, analysed, client):
        _acct, sv, analysis = analysed((0,), (5,))
        stage = client.get(f"/source-videos/{sv}").json()["stage"]

        _rerun(client, sv, analysis)

        assert client.get(f"/source-videos/{sv}").json()["stage"] == stage

    def test_a_lost_enqueue_is_recovered_by_the_reconciliation_sweep(
        self, analysed, client, drain, queue, clock, config, reconcile
    ):
        _acct, sv, analysis = analysed((0,), (5,))
        _rerun(client, sv, analysis)
        queue.messages.clear()  # the enqueue that never happened
        clock.advance(config.setting("jobs", "reconcile_after_seconds") + 1)

        assert reconcile() == 1
        drain()

        assert set(_by_title(_read(client, sv, analysis))) == {"title 5"}


class TestAKeepDuringTheRunIsHonoured:
    """The creator may Keep a proposed Candidate while the Re-run is calling the vendor;
    the swap re-reads decisions under the Analysis lock, so that Keep survives and nothing
    new lands on top of it."""

    @staticmethod
    def _keep_during_rerun(segmentation, monkeypatch, keep):
        original = segmentation.segment

        def segment(**kwargs):
            if len(segmentation.calls) == 1:  # the Re-run's call, not the Analysis's
                keep()
            return original(**kwargs)

        monkeypatch.setattr(segmentation, "segment", segment)

    def test_the_kept_candidate_survives_and_the_new_overlapping_one_is_dropped(
        self, analysed, client, drain, segmentation, monkeypatch
    ):
        _acct, sv, analysis = analysed((0, 1), (1, 5))
        title_1 = _by_title(_read(client, sv, analysis))["title 1"]
        self._keep_during_rerun(
            segmentation, monkeypatch, lambda: _decide(client, sv, analysis, title_1["id"], "kept")
        )

        _rerun(client, sv, analysis)
        drain()

        read = _read(client, sv, analysis)
        assert sorted((c["title"], c["state"]) for c in read["candidates"]) == [
            ("title 1", "kept"),
            ("title 5", "proposed"),
        ]
        assert _by_title(read)["title 1"]["id"] == title_1["id"]
        assert (read["rerun"]["used"], read["rerun"]["last_failed"]) == (1, False)

    def test_when_every_new_candidate_overlaps_nothing_is_replaced_and_it_fails(
        self, analysed, client, drain, segmentation, monkeypatch
    ):
        _acct, sv, analysis = analysed((0, 1), (1,))
        title_1 = _by_title(_read(client, sv, analysis))["title 1"]
        self._keep_during_rerun(
            segmentation, monkeypatch, lambda: _decide(client, sv, analysis, title_1["id"], "kept")
        )

        _rerun(client, sv, analysis)
        drain()

        read = _read(client, sv, analysis)
        assert sorted((c["title"], c["state"]) for c in read["candidates"]) == [
            ("title 0", "proposed"),
            ("title 1", "kept"),
        ]
        assert (read["rerun"]["used"], read["rerun"]["last_failed"]) == (0, True)


class TestRerunAllowance:
    def test_the_configured_bound_is_enforced_server_side(self, analysed, client, drain, config):
        config.server["analysis"]["max_segmentation_reruns"] = 2
        _acct, sv, analysis = analysed((0,), (5,), (6,), (7,))

        statuses = []
        for _ in range(3):
            statuses.append(_rerun(client, sv, analysis).status_code)
            drain()

        assert statuses == [201, 201, 409]
        read = _read(client, sv, analysis)
        assert set(_by_title(read)) == {"title 6"}
        assert (read["rerun"]["remaining"], read["rerun"]["available"]) == (0, False)
        refused = _rerun(client, sv, analysis)
        assert refused.json()["detail"] == config.public["copy"]["review"]["rerun_spent"]

    def test_the_default_bound_is_three(self, config):
        assert config.setting("analysis", "max_segmentation_reruns") == 3

    def test_a_failed_re_run_leaves_the_allowance_and_the_set_untouched(
        self, analysed, client, drain, segmentation, config
    ):
        config.server["analysis"]["max_segmentation_reruns"] = 1
        _acct, sv, analysis = analysed((0, 1), (5,))
        before = _read(client, sv, analysis)
        segmentation.fail_on_calls = {2}

        _rerun(client, sv, analysis)
        drain()

        failed = _read(client, sv, analysis)
        assert failed["candidates"] == before["candidates"]
        assert (failed["rerun"]["used"], failed["rerun"]["available"]) == (0, True)
        assert failed["rerun"]["last_failed"] is True
        assert _rerun(client, sv, analysis).status_code == 201
        drain()
        assert set(_by_title(_read(client, sv, analysis))) == {"title 5"}

    def test_a_re_run_that_finds_nothing_fails_and_keeps_the_previous_set(
        self, analysed, client, drain, config
    ):
        _acct, sv, analysis = analysed((0, 1), ())
        before = _read(client, sv, analysis)

        _rerun(client, sv, analysis)
        drain()

        after = _read(client, sv, analysis)
        assert after["candidates"] == before["candidates"]
        assert after["state"] == "succeeded"
        assert (after["rerun"]["used"], after["rerun"]["last_failed"]) == (0, True)

    def test_a_second_request_while_one_is_in_flight_starts_nothing_new(
        self, analysed, client, drain, segmentation
    ):
        _acct, sv, analysis = analysed((0,), (5,))

        with ThreadPoolExecutor(max_workers=4) as pool:
            responses = list(pool.map(lambda _: _rerun(client, sv, analysis), range(4)))
        drain()

        assert {r.status_code for r in responses} <= {200, 201}
        assert len({r.json()["job_id"] for r in responses}) == 1
        assert len(segmentation.calls) == 2
        assert _read(client, sv, analysis)["rerun"]["used"] == 1


class TestRerunWindow:
    def test_a_re_run_may_use_a_different_clip_length_window(
        self, analysed, client, drain, segmentation
    ):
        _acct, sv, analysis = analysed((0,), (5,))

        response = _rerun(client, sv, analysis, SHORT)
        drain()

        assert response.status_code == 201
        call = segmentation.calls[-1]
        assert (call["lo_seconds"], call["hi_seconds"]) == (15, 60)
        read = _read(client, sv, analysis)
        assert read["rerun"]["window"] == SHORT
        [candidate] = read["candidates"]
        assert 15 <= candidate["end_seconds"] - candidate["start_seconds"] <= 60

    def test_before_any_re_run_the_window_is_the_analysis_own(self, analysed, client):
        _acct, sv, analysis = analysed((0,), (5,))

        assert _read(client, sv, analysis)["rerun"]["window"] == STANDARD

    def test_an_unknown_preset_or_inverted_window_is_refused(self, analysed, client, segmentation):
        _acct, sv, analysis = analysed((0,), (5,))

        unknown = _rerun(client, sv, analysis, {**SHORT, "preset": "epic"})
        inverted = _rerun(client, sv, analysis, {**SHORT, "lo_seconds": 200, "hi_seconds": 20})

        assert (unknown.status_code, inverted.status_code) == (422, 422)
        assert _read(client, sv, analysis)["rerun"]["used"] == 0


class TestRerunAvailability:
    def test_not_while_the_analysis_is_still_running(
        self, client, sign_in_as, grant_credits, blob_store, media, drain
    ):
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        sv = _ready_source_video(client, blob_store, media, drain, duration_seconds=600)
        analysis = client.post(
            f"/source-videos/{sv}/analysis/confirm", json={**STANDARD, "candidate_count": 5}
        ).json()["analysis_id"]

        assert _rerun(client, sv, analysis).status_code == 409
        assert _read(client, sv, analysis)["rerun"]["available"] is False

    def test_not_on_a_failed_analysis(self, analysed, client, segmentation):
        _acct, sv, analysis = analysed(())

        assert _read(client, sv, analysis)["state"] == "failed"
        assert _rerun(client, sv, analysis).status_code == 409

    def test_another_account_cannot_re_run_this_analysis(
        self, analysed, client, second_client, make_account, sign_in_token
    ):
        _acct, sv, analysis = analysed((0,), (5,))
        make_account("other@example.com")
        second_client.post("/auth/session", json={"token": sign_in_token("other@example.com")})

        assert _rerun(second_client, sv, analysis).status_code == 404
        assert _read(client, sv, analysis)["rerun"]["used"] == 0
