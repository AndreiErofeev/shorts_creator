import math
from uuid import UUID

from vidrezo.api import store as api_store
from vidrezo.domain.analysis import ANALYSIS_REFERENCE_TYPE


def _upload_request(**overrides):
    request = {
        "kind": "upload",
        "filename": "clip.mp4",
        "declared_bytes": 1000,
        "rights_attested": True,
    }
    request.update(overrides)
    return request


def _make_ready_source_video(client, blob_store, media, drain, *, duration_seconds: float) -> str:
    """upload -> mark parts uploaded -> complete -> drain, with a known probed
    duration. No fixture hands this out directly (explore-kan-92.md §7)."""
    created = client.post("/source-videos", json=_upload_request()).json()
    source_video_id = created["id"]
    blob_store.mark_parts_uploaded(created["upload"]["upload_id"], [1])
    media.probed_duration_seconds = duration_seconds
    client.post(f"/source-videos/{source_video_id}/complete")
    drain()
    return source_video_id


def _quote_body(**overrides):
    body = {"preset": "standard", "lo_seconds": 30, "hi_seconds": 180}
    body.update(overrides)
    return body


def _confirm_body(**overrides):
    body = _quote_body(candidate_count=10)
    body.update(overrides)
    return body


class TestQuoteNeverCharges:
    """AC1 and 'browsing costs nothing' — pattern-matched on
    TestImportNeverChargesCredits (tests/test_source_video.py:886-899)."""

    def test_quote_reports_ceil_source_minutes(self, client, sign_in_as, blob_store, media, drain):
        sign_in_as("creator@example.com")
        source_video_id = _make_ready_source_video(
            client, blob_store, media, drain, duration_seconds=125
        )

        response = client.post(
            f"/source-videos/{source_video_id}/analysis/quote", json=_quote_body()
        )

        assert response.status_code == 200
        assert response.json()["credits"] == math.ceil(125 / 60)

    def test_quoting_any_number_of_times_with_any_parameters_writes_zero_ledger_entries(
        self, client, sign_in_as, blob_store, media, drain, clean_database
    ):
        account_id = sign_in_as("creator@example.com")
        source_video_id = _make_ready_source_video(
            client, blob_store, media, drain, duration_seconds=10800
        )

        for preset, lo, hi in [("short", 15, 60), ("standard", 5, 400), ("long", 60, 300)]:
            for _ in range(2):
                client.post(
                    f"/source-videos/{source_video_id}/analysis/quote",
                    json={"preset": preset, "lo_seconds": lo, "hi_seconds": hi},
                )

        with clean_database.connection() as conn:
            assert api_store.balance_for_account(conn, account_id=account_id) == 0
            assert api_store.entries_for_account(conn, account_id=account_id) == []


class TestSourceVideoNotReadyRefusesBothEndpoints:
    def test_quote_refuses_when_duration_is_none(self, client, sign_in_as):
        sign_in_as("creator@example.com")
        created = client.post("/source-videos", json=_upload_request()).json()

        response = client.post(
            f"/source-videos/{created['id']}/analysis/quote", json=_quote_body()
        )

        assert response.status_code == 422

    def test_confirm_refuses_when_duration_is_none(self, client, sign_in_as, queue):
        sign_in_as("creator@example.com")
        created = client.post("/source-videos", json=_upload_request()).json()

        response = client.post(
            f"/source-videos/{created['id']}/analysis/confirm", json=_confirm_body()
        )

        assert response.status_code == 422
        assert queue.bodies(kind="analysis") == []


class TestPresetClamp:
    """AC2: the backend takes lo/hi as parameters and clamps only to the absolute
    15s/300s bounds — an actual enforced rule on the request, not a comment."""

    def test_out_of_range_lo_hi_are_clamped_to_the_absolute_bounds(
        self, client, sign_in_as, blob_store, media, drain
    ):
        sign_in_as("creator@example.com")
        source_video_id = _make_ready_source_video(
            client, blob_store, media, drain, duration_seconds=10800
        )

        response = client.post(
            f"/source-videos/{source_video_id}/analysis/quote",
            json={"preset": "standard", "lo_seconds": 5, "hi_seconds": 400},
        )

        assert response.status_code == 200
        body = response.json()
        assert body["lo_seconds"] == 15
        assert body["hi_seconds"] == 300

    def test_confirm_persists_the_clamped_window_not_the_raw_request(
        self, client, sign_in_as, blob_store, media, drain, grant_credits, clean_database
    ):
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _make_ready_source_video(
            client, blob_store, media, drain, duration_seconds=10800
        )

        response = client.post(
            f"/source-videos/{source_video_id}/analysis/confirm",
            json={"preset": "standard", "lo_seconds": 5, "hi_seconds": 400, "candidate_count": 10},
        )

        assert response.status_code == 201
        analysis_id = response.json()["analysis_id"]
        with clean_database.connection() as conn:
            analysis = api_store.get_analysis(conn, analysis_id=UUID(analysis_id))
        assert analysis.clip_lo_seconds == 15
        assert analysis.clip_hi_seconds == 300

    def test_a_window_left_inverted_after_clamping_is_rejected(
        self, client, sign_in_as, blob_store, media, drain
    ):
        sign_in_as("creator@example.com")
        source_video_id = _make_ready_source_video(
            client, blob_store, media, drain, duration_seconds=10800
        )

        response = client.post(
            f"/source-videos/{source_video_id}/analysis/quote",
            json={"preset": "standard", "lo_seconds": 290, "hi_seconds": 20},
        )

        assert response.status_code == 422


class TestOfferableCandidateCounts:
    """AC3: an option is offered only when N <= source_seconds / typical_clip_seconds."""

    def test_offers_only_counts_the_typical_clip_length_budget_supports(
        self, client, sign_in_as, blob_store, media, drain, config
    ):
        sign_in_as("creator@example.com")
        typical = config.setting("analysis", "presets", "standard", "typical_clip_seconds")
        options = config.public["analysis"]["candidate_count_options"]
        duration = typical * 12  # budget = 12
        source_video_id = _make_ready_source_video(
            client, blob_store, media, drain, duration_seconds=duration
        )

        response = client.post(
            f"/source-videos/{source_video_id}/analysis/quote",
            json={"preset": "standard", "lo_seconds": 30, "hi_seconds": 180},
        )

        assert response.json()["offerable_candidate_counts"] == [n for n in options if n <= 12]

    def test_the_boundary_count_exactly_matching_the_budget_is_offered(
        self, client, sign_in_as, blob_store, media, drain, config
    ):
        sign_in_as("creator@example.com")
        typical = config.setting("analysis", "presets", "standard", "typical_clip_seconds")
        duration = typical * 10  # budget lands exactly on the offered option 10
        source_video_id = _make_ready_source_video(
            client, blob_store, media, drain, duration_seconds=duration
        )

        response = client.post(
            f"/source-videos/{source_video_id}/analysis/quote",
            json={"preset": "standard", "lo_seconds": 30, "hi_seconds": 180},
        )

        assert 10 in response.json()["offerable_candidate_counts"]

    def test_a_source_too_short_for_any_count_gets_an_empty_list_and_an_honest_note(
        self, client, sign_in_as, blob_store, media, drain, config
    ):
        sign_in_as("creator@example.com")
        typical = config.setting("analysis", "presets", "standard", "typical_clip_seconds")
        smallest_option = min(config.public["analysis"]["candidate_count_options"])
        duration = typical * (smallest_option - 1)  # budget just under the smallest option
        source_video_id = _make_ready_source_video(
            client, blob_store, media, drain, duration_seconds=duration
        )

        response = client.post(
            f"/source-videos/{source_video_id}/analysis/quote",
            json={"preset": "standard", "lo_seconds": 30, "hi_seconds": 180},
        )

        body = response.json()
        assert body["offerable_candidate_counts"] == []
        assert body["note"] == config.public["copy"]["analysis"]["too_short_for_any_count"]

    def test_confirm_refuses_a_candidate_count_not_offered_for_this_preset(
        self, client, sign_in_as, blob_store, media, drain, grant_credits, queue
    ):
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _make_ready_source_video(
            client, blob_store, media, drain, duration_seconds=60  # far too short for count=10
        )

        response = client.post(
            f"/source-videos/{source_video_id}/analysis/confirm", json=_confirm_body()
        )

        assert response.status_code == 422
        assert queue.bodies(kind="analysis") == []


class TestConfirmChargesExactlyOnce:
    """AC4: confirming writes exactly one Charge, referencing the Analysis."""

    def test_confirm_writes_exactly_one_charge_and_enqueues_exactly_one_job(
        self, client, sign_in_as, blob_store, media, drain, grant_credits, clean_database, queue
    ):
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _make_ready_source_video(
            client, blob_store, media, drain, duration_seconds=10800
        )

        response = client.post(
            f"/source-videos/{source_video_id}/analysis/confirm", json=_confirm_body()
        )

        assert response.status_code == 201
        body = response.json()
        assert body["credits_charged"] == 180
        analysis_id = body["analysis_id"]

        with clean_database.connection() as conn:
            entries = api_store.entries_for_account(conn, account_id=account_id)
        charges = [entry for entry in entries if entry[1] == "charge"]
        assert len(charges) == 1
        _id, kind, amount, actor, reference_type, reference_id, _note, _created_at = charges[0]
        assert amount == -180
        assert reference_type == ANALYSIS_REFERENCE_TYPE
        assert str(reference_id) == analysis_id

        # No Analysis pipeline handler exists yet (KAN-93) — assert on the queue, never
        # drain() an analysis Job (it would dead-letter and prove the opposite).
        assert len(queue.bodies(kind="analysis")) == 1


class TestDuplicateConfirmChargesOnce:
    """AC5 — pattern-matched on TestDuplicateCompleteRequest
    (tests/test_source_video.py:604-640), clock advanced between submits."""

    def test_a_second_identical_confirm_charges_once_and_returns_the_same_analysis_id(
        self,
        client,
        sign_in_as,
        blob_store,
        media,
        drain,
        grant_credits,
        clean_database,
        clock,
        queue,
    ):
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _make_ready_source_video(
            client, blob_store, media, drain, duration_seconds=10800
        )
        body = _confirm_body()

        first = client.post(f"/source-videos/{source_video_id}/analysis/confirm", json=body)
        clock.advance(1)  # a real duplicate does not arrive same-tick
        second = client.post(f"/source-videos/{source_video_id}/analysis/confirm", json=body)

        assert first.status_code < 300
        assert second.status_code < 300
        assert first.json()["analysis_id"] == second.json()["analysis_id"]

        with clean_database.connection() as conn:
            entries = api_store.entries_for_account(conn, account_id=account_id)
        charges = [entry for entry in entries if entry[1] == "charge"]
        assert len(charges) == 1
        assert len(queue.bodies(kind="analysis")) == 1


class TestDifferentParametersAreNotTreatedAsDuplicates:
    """D5: a Source Video may have several Analyses — different confirmed params get
    their own key, their own Analysis, their own Charge, not a silent no-op."""

    def test_a_different_window_on_the_same_source_video_gets_its_own_analysis_and_charge(
        self, client, sign_in_as, blob_store, media, drain, grant_credits, clean_database
    ):
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _make_ready_source_video(
            client, blob_store, media, drain, duration_seconds=10800
        )

        first = client.post(
            f"/source-videos/{source_video_id}/analysis/confirm",
            json={"preset": "standard", "lo_seconds": 30, "hi_seconds": 180, "candidate_count": 10},
        )
        second = client.post(
            f"/source-videos/{source_video_id}/analysis/confirm",
            json={"preset": "long", "lo_seconds": 60, "hi_seconds": 300, "candidate_count": 10},
        )

        assert first.status_code == 201
        assert second.status_code == 201
        assert first.json()["analysis_id"] != second.json()["analysis_id"]
        with clean_database.connection() as conn:
            entries = api_store.entries_for_account(conn, account_id=account_id)
        charges = [entry for entry in entries if entry[1] == "charge"]
        assert len(charges) == 2


class TestInsufficientBalanceBlocksConfirmation:
    """AC6: a short balance blocks confirmation and offers a request-credits path,
    not a dead end (D3) — no Mail Job, a structured refusal the UI can render."""

    def test_a_short_balance_refuses_confirmation_and_offers_a_request_credits_path(
        self, client, sign_in_as, blob_store, media, drain, clean_database, queue, config
    ):
        account_id = sign_in_as("creator@example.com")
        # No grant — balance stays 0.
        source_video_id = _make_ready_source_video(
            client, blob_store, media, drain, duration_seconds=10800
        )

        response = client.post(
            f"/source-videos/{source_video_id}/analysis/confirm", json=_confirm_body()
        )

        assert response.status_code == 422
        detail = response.json()["detail"]
        assert detail["balance"] == 0
        assert detail["credits_required"] == 180
        assert detail["shortfall"] == 180
        assert detail["request_credits_cta"] == config.public["copy"]["analysis"][
            "request_credits_cta"
        ]

        with clean_database.connection() as conn:
            assert api_store.balance_for_account(conn, account_id=account_id) == 0
            assert api_store.entries_for_account(conn, account_id=account_id) == []
        assert queue.bodies(kind="analysis") == []


class TestDefaultGrantCoversAThreeHourSourceVideo:
    """AC7 / D2: the invariant, computed from config — not a hard-coded 180."""

    def test_default_grant_amount_covers_the_source_video_ceiling(self, config):
        max_duration_seconds = config.setting("source_video", "max_duration_seconds")
        default_grant = config.setting("credit_ledger", "default_grant_amount")

        assert default_grant >= math.ceil(max_duration_seconds / 60)


class TestAnalysisAuthorization:
    def test_quote_and_confirm_404_for_a_source_video_owned_by_someone_else(
        self,
        client,
        second_client,
        sign_in_as,
        make_account,
        sign_in_token,
        blob_store,
        media,
        drain,
    ):
        sign_in_as("owner@example.com")
        source_video_id = _make_ready_source_video(
            client, blob_store, media, drain, duration_seconds=600
        )

        make_account("intruder@example.com")
        token = sign_in_token("intruder@example.com")
        assert second_client.post("/auth/session", json={"token": token}).status_code == 200

        quote = second_client.post(
            f"/source-videos/{source_video_id}/analysis/quote", json=_quote_body()
        )
        confirm = second_client.post(
            f"/source-videos/{source_video_id}/analysis/confirm", json=_confirm_body()
        )
        assert quote.status_code == 404
        assert confirm.status_code == 404
