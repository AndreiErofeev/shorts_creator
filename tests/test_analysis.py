import math
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import timedelta
from uuid import UUID, uuid4

import psycopg
import pytest

from vidrezo.api import store as api_store
from vidrezo.api.routes.analysis import ConfirmRequest, confirm_analysis
from vidrezo.domain.analysis import ANALYSIS_REFERENCE_TYPE, idempotency_key_for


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

    @pytest.mark.parametrize(
        ("duration_seconds", "credits"),
        [
            (60.0, 1),
            (60.000000000001, 1),  # KAN-121: float noise above a minute is not a started minute
            (3600.0000000004, 60),
            (60.5, 2),  # a genuinely-just-over duration still rounds up
            (60.001, 2),
        ],
    )
    def test_quote_ignores_float_noise_but_keeps_the_real_minute_boundary(
        self, client, sign_in_as, blob_store, media, drain, duration_seconds, credits
    ):
        sign_in_as("creator@example.com")
        source_video_id = _make_ready_source_video(
            client, blob_store, media, drain, duration_seconds=duration_seconds
        )

        response = client.post(
            f"/source-videos/{source_video_id}/analysis/quote", json=_quote_body()
        )

        assert response.json()["credits"] == credits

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


class TestReconfirmingAfterAFailedAnalysisIsAChargedRetry:
    """KAN-96 supersedes repair cycle 1 here. A FAILED Analysis Job means its Analysis
    failed and was refunded, so a free new attempt against it would be work nobody paid
    for. Re-confirming the same parameters is a retry: a new Analysis, charged again,
    netting to zero against the refund (ADR 0001). The failure is arranged by failing the
    vendor call, so the runner marks the Job FAILED.
    """

    def test_reconfirming_after_the_job_failed_charges_a_new_analysis(
        self,
        client,
        sign_in_as,
        blob_store,
        media,
        drain,
        grant_credits,
        clean_database,
        clock,
        transcription,
    ):
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _make_ready_source_video(
            client, blob_store, media, drain, duration_seconds=10800
        )
        body = _confirm_body()

        first = client.post(f"/source-videos/{source_video_id}/analysis/confirm", json=body)
        assert first.status_code == 201

        # A worker picks the Analysis Job up and the vendor call fails, so the job lands
        # FAILED -- the precondition, arranged through the real handler and runner
        # rather than by writing 'failed' into the table by hand.
        transcription.fail_on_calls = {1}
        drain()
        with clean_database.connection() as conn:
            assert conn.execute("SELECT status FROM job WHERE kind = 'analysis'").fetchone() == (
                "failed",
            )

        clock.advance(1)
        second = client.post(f"/source-videos/{source_video_id}/analysis/confirm", json=body)

        assert second.status_code == 201
        assert second.json()["analysis_id"] != first.json()["analysis_id"]
        with clean_database.connection() as conn:
            entries = api_store.entries_for_account(conn, account_id=account_id)
            analysis_count = conn.execute("SELECT count(*) FROM analysis").fetchone()[0]
        assert sorted(entry[2] for entry in entries if entry[1] != "grant") == [-180, -180, 180]
        assert analysis_count == 2

    def test_the_retry_enqueues_a_new_attempt_against_the_new_analysis(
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
        transcription,
    ):
        """Pins the reference, not just the count: the new attempt belongs to the new,
        charged Analysis, never to the refunded one."""
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _make_ready_source_video(
            client, blob_store, media, drain, duration_seconds=10800
        )
        body = _confirm_body()

        client.post(f"/source-videos/{source_video_id}/analysis/confirm", json=body)
        transcription.fail_on_calls = {1}
        drain()
        clock.advance(1)
        second = client.post(f"/source-videos/{source_video_id}/analysis/confirm", json=body)

        retry_analysis_id = second.json()["analysis_id"]
        with clean_database.connection() as conn:
            jobs = conn.execute(
                "SELECT status, attempt, reference_id, id FROM job WHERE kind = 'analysis'"
                " ORDER BY attempt"
            ).fetchall()
        assert [(status, attempt) for status, attempt, _ref, _id in jobs] == [
            ("failed", 1),
            ("queued", 2),
        ]
        assert str(jobs[1][2]) == retry_analysis_id

        # drain() dead-lettered attempt 1, so the one message still on the queue is the
        # retry -- pinned by job id, since a count alone would also pass on a stale
        # message for the attempt that already failed.
        retry_job_id = next(str(job_id) for _s, attempt, _ref, job_id in jobs if attempt == 2)
        assert [body["job_id"] for body in queue.bodies(kind="analysis")] == [retry_job_id]

    def test_a_still_queued_job_is_not_given_a_second_attempt(
        self, client, sign_in_as, blob_store, media, drain, grant_credits,
        clean_database, clock, queue,
    ):
        """The retry branch is for FAILED only. A duplicate confirm arriving while the
        first attempt is still queued must stay the plain no-op AC5 asks for, or every
        double-click would multiply the work queue.
        """
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _make_ready_source_video(
            client, blob_store, media, drain, duration_seconds=10800
        )
        body = _confirm_body()

        client.post(f"/source-videos/{source_video_id}/analysis/confirm", json=body)
        clock.advance(1)
        client.post(f"/source-videos/{source_video_id}/analysis/confirm", json=body)

        with clean_database.connection() as conn:
            jobs = conn.execute(
                "SELECT status, attempt FROM job WHERE kind = 'analysis'"
            ).fetchall()
        assert jobs == [("queued", 1)]
        assert len(queue.bodies(kind="analysis")) == 1


class TestTheResponseSeparatesCostFromWhatThisCallCharged:
    """Repair cycle 2. `credits_charged` used to report the quote on every 2xx, including
    the no-op paths that write no Charge -- while this endpoint's own docstring claimed
    the opposite. A client that decremented a cached balance by that field on each 2xx
    would double-count. `analysis_cost` now always reports what the Analysis cost;
    `credits_charged` reports only what this particular call moved.
    """

    def test_the_first_confirm_reports_the_cost_and_charges_it(
        self, client, sign_in_as, blob_store, media, drain, grant_credits
    ):
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _make_ready_source_video(
            client, blob_store, media, drain, duration_seconds=10800
        )

        body = client.post(
            f"/source-videos/{source_video_id}/analysis/confirm", json=_confirm_body()
        ).json()

        assert body["analysis_cost"] == 180
        assert body["credits_charged"] == 180

    def test_a_duplicate_confirm_reports_the_cost_but_charges_nothing(
        self, client, sign_in_as, blob_store, media, drain, grant_credits, clock
    ):
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _make_ready_source_video(
            client, blob_store, media, drain, duration_seconds=10800
        )
        request = _confirm_body()

        client.post(f"/source-videos/{source_video_id}/analysis/confirm", json=request)
        clock.advance(1)
        second = client.post(
            f"/source-videos/{source_video_id}/analysis/confirm", json=request
        ).json()

        assert second["analysis_cost"] == 180
        assert second["credits_charged"] == 0

    def test_a_retry_after_a_failed_job_reports_the_cost_and_charges_it_again(
        self, client, sign_in_as, blob_store, media, drain, grant_credits, clock, transcription
    ):
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _make_ready_source_video(
            client, blob_store, media, drain, duration_seconds=10800
        )
        request = _confirm_body()

        client.post(f"/source-videos/{source_video_id}/analysis/confirm", json=request)
        transcription.fail_on_calls = {1}
        drain()  # the vendor call fails -> the Job lands FAILED, the Analysis refunded
        clock.advance(1)
        retry = client.post(
            f"/source-videos/{source_video_id}/analysis/confirm", json=request
        ).json()

        # KAN-96 / ADR 0001: a retry is a new Analysis, charged again.
        assert retry["analysis_cost"] == 180
        assert retry["credits_charged"] == 180


class TestBalanceWouldGoNegativeStillRefusesInAC6Shape:
    """`insert_credit_entry` raises `BalanceWouldGoNegative`, a DIFFERENT class from the
    route's own `InsufficientBalance`. With the seed-0 lock held across the read and the
    write the store's guard cannot fire first -- both evaluate `balance < credits` under
    the same reentrant lock -- so this is a structural backstop, not a reachable bug.

    It is tested at the handler rather than left to reasoning because the failure mode is
    silent and expensive: if anything ever weakens that lock or lets the two predicates
    drift, AC6's structured refusal degrades into an unhandled 500, and nothing else in
    the suite would notice. Forced here at the store seam, which is the only honest way
    to reach a branch the lock otherwise makes unreachable.
    """

    def test_the_store_guard_firing_still_produces_the_structured_422_not_a_500(
        self, client, sign_in_as, blob_store, media, drain, grant_credits, monkeypatch
    ):
        from vidrezo.api.routes import analysis as analysis_module
        from vidrezo.domain.credit_ledger import BalanceWouldGoNegative

        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _make_ready_source_video(
            client, blob_store, media, drain, duration_seconds=10800
        )

        def refuse(*args, **kwargs):
            raise BalanceWouldGoNegative("forced at the store seam")

        monkeypatch.setattr(analysis_module.store, "insert_credit_entry", refuse)

        response = client.post(
            f"/source-videos/{source_video_id}/analysis/confirm", json=_confirm_body()
        )

        assert response.status_code == 422
        detail = response.json()["detail"]
        assert detail["error"] == "insufficient_balance"
        assert detail["credits_required"] == 180
        assert detail["balance"] == 500  # re-read on a fresh connection, not guessed
        assert detail["shortfall"] == 180 - 500
        assert detail["request_credits_cta"]


class TestTheChargeIsCeiledOnTheMoneyPathNotJustInTheQuote:
    """Every other confirm test uses a duration that is an exact multiple of 60s, so
    `source_seconds / 60` and `ceil(source_seconds / 60)` coincide and none of them can
    tell the two apart -- a regression dropping the ceil would write fractional Credit
    charges and pass the whole AC4/AC5/AC6 suite. 155s is deliberately not a whole number
    of minutes: 155/60 = 2.58..., which must be charged as 3.
    """

    def test_a_non_exact_minute_duration_is_charged_the_ceiled_amount(
        self, client, sign_in_as, blob_store, media, drain, grant_credits, clean_database
    ):
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _make_ready_source_video(
            client, blob_store, media, drain, duration_seconds=155
        )

        # preset "short" (typical_clip_seconds=30) is the only one a 155s source can fill
        # at the smallest offered count: 5 x 30 = 150 <= 155.
        response = client.post(
            f"/source-videos/{source_video_id}/analysis/confirm",
            json={"preset": "short", "lo_seconds": 15, "hi_seconds": 60, "candidate_count": 5},
        )

        assert response.status_code == 201
        assert response.json()["credits_charged"] == 3
        with clean_database.connection() as conn:
            entries = api_store.entries_for_account(conn, account_id=account_id)
        charges = [entry for entry in entries if entry[1] == "charge"]
        assert [entry[2] for entry in charges] == [-3]  # the ledger, not just the response


class TestOneChargePerReferenceIsEnforcedByTheDatabase:
    """Repair cycle 2 / migration 0013. Reapplies KAN-88's decision D-A -- every hard
    ledger invariant enforced twice -- to the rule KAN-92 introduced. The advisory lock
    is what makes a second Charge unreachable through the API; this is what makes it
    impossible through anything else, which matters because the ledger is append-only
    and a second Charge could never be corrected, only offset.
    """

    def test_a_second_charge_against_the_same_analysis_is_refused_by_the_index(
        self, client, sign_in_as, blob_store, media, drain, grant_credits,
        clean_database, ports, config,
    ):
        import psycopg

        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _make_ready_source_video(
            client, blob_store, media, drain, duration_seconds=10800
        )
        analysis_id = client.post(
            f"/source-videos/{source_video_id}/analysis/confirm", json=_confirm_body()
        ).json()["analysis_id"]

        # Bypass the route entirely -- an admin re-run, raw SQL, a future caller that
        # skips the store's choke point. The database must still refuse.
        with clean_database.connection() as conn:
            conn.autocommit = False
            try:
                api_store.insert_credit_entry(
                    conn,
                    account_id=account_id,
                    kind="charge",
                    amount=-180,
                    actor="test:second-charge",
                    reference_type=ANALYSIS_REFERENCE_TYPE,
                    reference_id=UUID(analysis_id),
                    note="a second Charge for work already paid for",
                    now=ports.clock.now(),
                    config=config,
                )
            except psycopg.errors.UniqueViolation:
                pass
            else:
                raise AssertionError("the database allowed a second Charge for one Analysis")

    def test_a_refund_and_grants_against_the_same_reference_stay_allowed(
        self,
        client,
        sign_in_as,
        blob_store,
        media,
        drain,
        grant_credits,
        clean_database,
        ports,
        config,
    ):
        """The index is deliberately narrow. Non-charge entries against one reference are
        legitimate -- a refund of a charge points at the same Analysis -- so constraining
        them would forbid real work. KAN-96 (0016) caps Refunds at one per Analysis; an
        admin's is allowed on any Analysis (ADR 0001), so it stands in for it here.
        """
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _make_ready_source_video(
            client, blob_store, media, drain, duration_seconds=10800
        )
        analysis_id = client.post(
            f"/source-videos/{source_video_id}/analysis/confirm", json=_confirm_body()
        ).json()["analysis_id"]

        with clean_database.connection() as conn:
            conn.autocommit = False
            # KAN-99 (0020): a Refund reverses the whole Charge, 180 for this 3-hour source.
            for kind, amount, note in (
                ("refund", 180, "a refund"),
                ("grant", 90, "first grant"),
                ("grant", 90, "second grant"),
            ):
                api_store.insert_credit_entry(
                    conn,
                    account_id=account_id,
                    kind=kind,
                    amount=amount,
                    actor="admin:ops",
                    reference_type=ANALYSIS_REFERENCE_TYPE,
                    reference_id=UUID(analysis_id),
                    note=note,
                    now=ports.clock.now(),
                    config=config,
                )
            entries = api_store.entries_for_account(conn, account_id=account_id)

        against_it = [entry[1] for entry in entries if entry[5] == UUID(analysis_id)]
        assert sorted(against_it) == ["charge", "grant", "grant", "refund"]


class TestTwoDistinctConfirmsCannotBothSpendTheLastCredits:
    """The existing concurrency tests race *duplicate* confirms, which the seed-2
    idempotency lock serialises. Nothing covered the other race: two genuinely
    DIFFERENT Analyses (different parameters, so different idempotency keys, so that
    lock never engages) competing for a balance that covers only one of them.

    Pins the invariant rather than the mechanism -- exactly one Charge, a balance that
    never goes below zero, and a loser that gets AC6's structured refusal rather than a
    500. That is deliberate: measured during repair cycle 2, removing the route's own
    seed-0 lock changes none of these, because `insert_credit_entry` re-acquires it and
    migration 0007's trigger backstops both. A test written to fail on that line's
    removal would be asserting an implementation detail nothing observable depends on.
    """

    def test_the_loser_is_refused_in_ac6_shape_and_the_balance_never_goes_negative(
        self, client, sign_in_as, blob_store, media, drain, grant_credits, clean_database
    ):
        from concurrent.futures import ThreadPoolExecutor

        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 180)  # covers exactly one 180-Credit Analysis
        source_video_id = _make_ready_source_video(
            client, blob_store, media, drain, duration_seconds=10800
        )
        requests = [
            {"preset": "standard", "lo_seconds": 30, "hi_seconds": 180, "candidate_count": 10},
            {"preset": "long", "lo_seconds": 60, "hi_seconds": 300, "candidate_count": 10},
        ]

        def confirm(request):
            response = client.post(
                f"/source-videos/{source_video_id}/analysis/confirm", json=request
            )
            return response.status_code, response.json()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(confirm, requests))

        statuses = sorted(status for status, _body in results)
        assert statuses == [201, 422], f"expected one winner and one refusal, got {statuses}"

        with clean_database.connection() as conn:
            entries = api_store.entries_for_account(conn, account_id=account_id)
            analysis_count = conn.execute("SELECT count(*) FROM analysis").fetchone()[0]
        charges = [entry for entry in entries if entry[1] == "charge"]
        assert [entry[2] for entry in charges] == [-180]
        assert sum(entry[2] for entry in entries) == 0  # never below zero
        assert analysis_count == 1  # the loser's Analysis rolled back with its Charge

        refusal = next(body for status, body in results if status == 422)["detail"]
        assert refusal["error"] == "insufficient_balance"
        assert refusal["shortfall"] == 180
        assert refusal["request_credits_cta"]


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

    def test_an_invite_link_created_without_an_amount_grants_the_configured_default(
        self, clean_database, config, ports
    ):
        """The invariant above only means something if a real code path takes the
        default. `create_invite_link` used to require an explicit amount, which left
        `default_grant_amount` an orphan key that nothing could read -- AC7 pinned as
        arithmetic between two numbers rather than as behaviour. KAN-109's admin route
        is the first HTTP caller; this is the seam it will call.
        """
        now = ports.clock.now()
        with clean_database.connection() as conn:
            link_id = api_store.create_invite_link(
                conn,
                source_video_retention_days=14,
                clip_retention_days=7,
                feature_flags=[],
                max_uses=1,
                expires_at=now + timedelta(days=7),
                now=now,
                config=config,
            )
            granted = conn.execute(
                "SELECT credit_grant_amount FROM invite_link WHERE id = %s", (link_id,)
            ).fetchone()[0]

        assert granted == config.setting("credit_ledger", "default_grant_amount")

    def test_an_explicit_amount_still_wins_over_the_default(
        self, clean_database, config, ports
    ):
        """Defaulting must not become overriding -- KAN-90's existing callers pass their
        own amount and have to keep getting it.
        """
        now = ports.clock.now()
        with clean_database.connection() as conn:
            link_id = api_store.create_invite_link(
                conn,
                credit_grant_amount=7,
                source_video_retention_days=14,
                clip_retention_days=7,
                feature_flags=[],
                max_uses=1,
                expires_at=now + timedelta(days=7),
                now=now,
                config=config,
            )
            granted = conn.execute(
                "SELECT credit_grant_amount FROM invite_link WHERE id = %s", (link_id,)
            ).fetchone()[0]

        assert granted == 7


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


class _ShortLockTimeoutPool:
    """Test-only proxy matching `pool.connection()`, copied from test_source_video.py's
    `_ShortLockTimeoutPool` (KAN-91 repair cycle 2). Sets a short `lock_timeout` on the
    checked-out connection so a genuine block on another session's still-open advisory
    lock raises `psycopg.errors.LockNotAvailable` in milliseconds instead of hanging the
    test forever. Not imported from that module — test files in this repo don't share
    private helpers across each other.
    """

    def __init__(self, pool):
        self._pool = pool

    @contextmanager
    def connection(self):
        with self._pool.connection() as conn:
            conn.autocommit = True
            conn.execute("SET lock_timeout = '200ms'")
            try:
                yield conn
            finally:
                try:
                    conn.rollback()
                except Exception:
                    pass
                try:
                    conn.autocommit = True
                    conn.execute("SET lock_timeout = DEFAULT")
                except Exception:
                    pass


class TestConcurrentDoubleSubmitIsSerialisedNotSequential:
    """(a): TestDuplicateConfirmChargesOnce posts twice in sequence -- that proves
    nothing about two requests actually racing on the wire. `confirm_analysis` takes
    `pg_advisory_xact_lock(hashtextextended(idempotency_key, 2))` as the very first
    statement of its write transaction, before `job_by_idempotency_key` is even read.

    The deterministic proof below mirrors this repo's own established shape for races
    that must not depend on OS thread scheduling, pool warmth or machine speed --
    test_source_video.py's `test_concurrent_imports_do_not_race_past_the_cap` and
    test_credit_ledger.py's `test_the_trigger_alone_does_not_stop_a_true_concurrent_race`
    (see commit 36097df: a ThreadPoolExecutor version of the import-cap test passed 6/6
    in isolation and failed 8/8 in the full suite, because a cold connection pool
    accidentally serialises racing threads). An outer connection takes the exact lock a
    real in-flight confirm would already be holding, uncommitted; the real
    `confirm_analysis` function is then called as a genuine second, concurrent caller
    -- not a mock, the actual production code -- through a connection with a short
    `lock_timeout` so a real block surfaces as `LockNotAvailable` in ~200ms instead of
    deadlocking the test.

    A belt-and-braces real-thread test follows this one: N threads issue the identical
    confirm concurrently through `confirm_analysis` itself. Kept only because it was
    verified empirically (mutation below) to fail reliably against this exact lock --
    per 36097df's lesson, a thread race that does not reliably fail against a reverted
    fix is worthless and would have been deleted instead.
    """

    def test_a_second_identical_confirm_blocks_on_the_firsts_uncommitted_lock(
        self,
        client,
        sign_in_as,
        blob_store,
        media,
        drain,
        grant_credits,
        clean_database,
        ports,
        config,
    ):
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _make_ready_source_video(
            client, blob_store, media, drain, duration_seconds=10800
        )
        key = idempotency_key_for(
            source_video_id=UUID(source_video_id),
            preset="standard",
            lo_seconds=30,
            hi_seconds=180,
            candidate_count=10,
        )

        with clean_database.connection() as conn_outer:  # opened, never committed below
            conn_outer.autocommit = False
            # The exact lock, the exact seed (2) a real first confirm would be holding
            # mid-transaction, right before it would have checked job_by_idempotency_key.
            conn_outer.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 2))", (key,))

            with pytest.raises(psycopg.errors.LockNotAvailable):
                confirm_analysis(
                    UUID(source_video_id),
                    ConfirmRequest(
                        preset="standard", lo_seconds=30, hi_seconds=180, candidate_count=10
                    ),
                    pool=_ShortLockTimeoutPool(clean_database),
                    ports=ports,
                    config=config,
                    account=(account_id, "creator@example.com"),
                )

        # Nothing was written by either side: outer never wrote anything, inner never
        # got past the lock.
        with clean_database.connection() as conn:
            assert conn.execute("SELECT count(*) FROM analysis").fetchone()[0] == 0
            entries = api_store.entries_for_account(conn, account_id=account_id)
        assert [entry for entry in entries if entry[1] == "charge"] == []

    def test_n_real_concurrent_identical_confirms_still_produce_exactly_one_charge(
        self,
        client,
        sign_in_as,
        blob_store,
        media,
        drain,
        grant_credits,
        clean_database,
        ports,
        config,
    ):
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _make_ready_source_video(
            client, blob_store, media, drain, duration_seconds=10800
        )
        request = ConfirmRequest(
            preset="standard", lo_seconds=30, hi_seconds=180, candidate_count=10
        )

        def attempt(_i: int) -> dict:
            return confirm_analysis(
                UUID(source_video_id),
                request,
                pool=clean_database,
                ports=ports,
                config=config,
                account=(account_id, "creator@example.com"),
            )

        with ThreadPoolExecutor(max_workers=16) as executor:
            results = list(executor.map(attempt, range(16)))

        assert {result["analysis_id"] for result in results} == {results[0]["analysis_id"]}
        with clean_database.connection() as conn:
            entries = api_store.entries_for_account(conn, account_id=account_id)
        charges = [entry for entry in entries if entry[1] == "charge"]
        assert len(charges) == 1


class TestChargeReferenceIdPointsAtTheRealAnalysis:
    """(b): credit_entry.reference_id/reference_type carry no foreign key --
    migrations/0002_credit_ledger.sql leaves both columns unconstrained, since
    reference_type is polymorphic across several tables (ADR 0001). A Charge whose
    reference_id pointed at the wrong row (the Source Video, a stale Analysis, a bare
    uuid4()) would pass every existing assertion that checks reference_id is merely
    non-null and reference_type == 'analysis'. Nothing but a test closes that gap.
    """

    def test_the_charges_reference_id_resolves_to_the_analysis_this_confirmation_made(
        self, client, sign_in_as, blob_store, media, drain, grant_credits, clean_database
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
        analysis_id = response.json()["analysis_id"]

        with clean_database.connection() as conn:
            entries = api_store.entries_for_account(conn, account_id=account_id)
            charge = next(entry for entry in entries if entry[1] == "charge")
            reference_id = charge[5]
            analysis = api_store.get_analysis(conn, analysis_id=reference_id)

        assert analysis is not None
        assert str(analysis.id) == analysis_id
        assert analysis.account_id == account_id
        assert str(analysis.source_video_id) == source_video_id
        assert analysis.preset == "standard"
        assert analysis.candidate_count == 10


class TestTransactionalityUnderForcedFailure:
    """(c): one transaction writes Analysis, Charge and Job (D1's order); enqueue runs
    only after it commits. Three places the process can die, three different honest
    answers about what the database is left holding.
    """

    def _confirm_request(self) -> ConfirmRequest:
        return ConfirmRequest(preset="standard", lo_seconds=30, hi_seconds=180, candidate_count=10)

    def test_a_crash_between_insert_analysis_and_insert_credit_entry_leaves_nothing(
        self,
        client,
        sign_in_as,
        blob_store,
        media,
        drain,
        grant_credits,
        clean_database,
        ports,
        config,
        queue,
        monkeypatch,
    ):
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _make_ready_source_video(
            client, blob_store, media, drain, duration_seconds=10800
        )

        def boom(*args, **kwargs):
            raise RuntimeError("simulated crash before insert_credit_entry")

        monkeypatch.setattr(api_store, "insert_credit_entry", boom)

        with pytest.raises(RuntimeError, match="simulated crash before insert_credit_entry"):
            confirm_analysis(
                UUID(source_video_id),
                self._confirm_request(),
                pool=clean_database,
                ports=ports,
                config=config,
                account=(account_id, "creator@example.com"),
            )

        with clean_database.connection() as conn:
            assert conn.execute("SELECT count(*) FROM analysis").fetchone()[0] == 0
            entries = api_store.entries_for_account(conn, account_id=account_id)
            assert [entry for entry in entries if entry[1] == "charge"] == []
            job_count = conn.execute(
                "SELECT count(*) FROM job WHERE kind = 'analysis'"
            ).fetchone()[0]
            assert job_count == 0
        assert queue.bodies(kind="analysis") == []

    def test_a_crash_between_insert_credit_entry_and_insert_job_leaves_nothing(
        self,
        client,
        sign_in_as,
        blob_store,
        media,
        drain,
        grant_credits,
        clean_database,
        ports,
        config,
        queue,
        monkeypatch,
    ):
        """Also (b)'s second half: the Charge this forces into existence mid-transaction
        cannot survive on its own once the transaction rolls back -- a ledger row can
        never outlive the Analysis it was charged for.
        """
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _make_ready_source_video(
            client, blob_store, media, drain, duration_seconds=10800
        )

        def boom(*args, **kwargs):
            raise RuntimeError("simulated crash before insert_job")

        monkeypatch.setattr(api_store, "insert_job", boom)

        with pytest.raises(RuntimeError, match="simulated crash before insert_job"):
            confirm_analysis(
                UUID(source_video_id),
                self._confirm_request(),
                pool=clean_database,
                ports=ports,
                config=config,
                account=(account_id, "creator@example.com"),
            )

        with clean_database.connection() as conn:
            assert conn.execute("SELECT count(*) FROM analysis").fetchone()[0] == 0
            # The Charge insert_credit_entry actually wrote is gone too -- same
            # transaction, same rollback.
            entries = api_store.entries_for_account(conn, account_id=account_id)
            assert [entry for entry in entries if entry[1] == "charge"] == []
            job_count = conn.execute(
                "SELECT count(*) FROM job WHERE kind = 'analysis'"
            ).fetchone()[0]
            assert job_count == 0
        assert queue.bodies(kind="analysis") == []

    def test_a_crash_after_commit_but_before_enqueue_is_recovered_by_the_sweep(
        self,
        client,
        sign_in_as,
        blob_store,
        media,
        drain,
        reconcile,
        grant_credits,
        clean_database,
        ports,
        config,
        queue,
        clock,
        transcription,
        monkeypatch,
    ):
        """The real at-least-once seam: a committed Analysis, Charge and queued Job row
        with no message is possible. drain() alone never finds it; the reconciliation
        sweep (KAN-120) re-enqueues it once it is older than the threshold, and the
        charged Analysis actually runs -- charged exactly once.
        """
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 500)
        source_video_id = _make_ready_source_video(
            client, blob_store, media, drain, duration_seconds=10800
        )

        def boom(body):
            raise RuntimeError("simulated crash after commit, before enqueue")

        monkeypatch.setattr(queue, "enqueue", boom)

        with pytest.raises(RuntimeError, match="simulated crash after commit, before enqueue"):
            confirm_analysis(
                UUID(source_video_id),
                self._confirm_request(),
                pool=clean_database,
                ports=ports,
                config=config,
                account=(account_id, "creator@example.com"),
            )
        monkeypatch.undo()  # restore the real enqueue before draining anything else

        assert drain() == 0
        clock.advance(config.setting("jobs", "reconcile_after_seconds") + 1)
        reconcile()
        drain()

        with clean_database.connection() as conn:
            job_status = conn.execute(
                "SELECT status FROM job WHERE kind = 'analysis'"
            ).fetchall()
            entries = api_store.entries_for_account(conn, account_id=account_id)
        assert job_status == [("succeeded",)]
        assert len([entry for entry in entries if entry[1] == "charge"]) == 1
        assert transcription.calls


class TestInsufficientBalanceBoundaryIsExact:
    """(d) AC6: a balance exactly equal to the quote must succeed; one Credit short
    must be refused with the full structured body (balance, credits_required,
    shortfall, request_credits_cta)."""

    def test_a_balance_exactly_equal_to_the_quote_succeeds(
        self, client, sign_in_as, blob_store, media, drain, grant_credits, clean_database
    ):
        account_id = sign_in_as("creator@example.com")
        source_video_id = _make_ready_source_video(
            client, blob_store, media, drain, duration_seconds=10800
        )
        grant_credits(account_id, 180)  # exactly ceil(10800/60), the quote for _confirm_body()

        response = client.post(
            f"/source-videos/{source_video_id}/analysis/confirm", json=_confirm_body()
        )

        assert response.status_code == 201
        with clean_database.connection() as conn:
            assert api_store.balance_for_account(conn, account_id=account_id) == 0

    def test_one_credit_short_of_the_quote_is_refused_with_the_full_body(
        self, client, sign_in_as, blob_store, media, drain, grant_credits, clean_database, config
    ):
        account_id = sign_in_as("creator@example.com")
        source_video_id = _make_ready_source_video(
            client, blob_store, media, drain, duration_seconds=10800
        )
        grant_credits(account_id, 179)  # one Credit short of the 180-Credit quote

        response = client.post(
            f"/source-videos/{source_video_id}/analysis/confirm", json=_confirm_body()
        )

        assert response.status_code == 422
        detail = response.json()["detail"]
        assert detail["error"] == "insufficient_balance"
        assert detail["balance"] == 179
        assert detail["credits_required"] == 180
        assert detail["shortfall"] == 1
        assert (
            detail["request_credits_cta"]
            == config.public["copy"]["analysis"]["request_credits_cta"]
        )
        with clean_database.connection() as conn:
            assert api_store.balance_for_account(conn, account_id=account_id) == 179
            entries = api_store.entries_for_account(conn, account_id=account_id)
        assert [entry for entry in entries if entry[1] == "charge"] == []


class TestExactDivisionBoundaryChargesSuccessfully:
    """(e) AC3, through the money path: TestOfferableCandidateCounts's own boundary
    test only calls /quote. An off-by-one in offerable_candidate_counts's `n <=
    budget` would still pass that test's assertion style if it broke in the direction
    of offering *fewer* counts near the boundary on a real float division -- confirm
    is where a refused-but-should-be-offered count actually costs the user their
    click. This drives the exact-division case through /confirm and checks the
    Charge actually lands.
    """

    def test_a_duration_exactly_typical_times_count_lets_confirm_charge_for_that_count(
        self, client, sign_in_as, blob_store, media, drain, grant_credits, clean_database, config
    ):
        account_id = sign_in_as("creator@example.com")
        typical = config.setting("analysis", "presets", "standard", "typical_clip_seconds")
        count = 10  # a real offered option (defaults.toml candidate_count_options)
        duration = typical * count  # budget lands exactly on `count`
        grant_credits(account_id, 500)
        source_video_id = _make_ready_source_video(
            client, blob_store, media, drain, duration_seconds=duration
        )

        response = client.post(
            f"/source-videos/{source_video_id}/analysis/confirm",
            json={
                "preset": "standard",
                "lo_seconds": 30,
                "hi_seconds": 180,
                "candidate_count": count,
            },
        )

        assert response.status_code == 201
        assert response.json()["credits_charged"] == math.ceil(duration / 60)
        with clean_database.connection() as conn:
            entries = api_store.entries_for_account(conn, account_id=account_id)
        assert len([entry for entry in entries if entry[1] == "charge"]) == 1


class TestQuoteAuthorizationDoesNotLeakExistence:
    """(f): the already-answered test proves quote and confirm both 404 for someone
    else's Source Video. Two gaps that leaves open: whether that 404 is
    indistinguishable from a Source Video that was never created at all (existence
    leak), and whether confirm's 404 genuinely writes nothing for the intruder's own
    account (the existing test never reads the database back)."""

    def test_a_nonexistent_source_video_and_someone_elses_real_one_get_identical_404s(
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

        owned_by_someone_else = second_client.post(
            f"/source-videos/{source_video_id}/analysis/quote", json=_quote_body()
        )
        never_existed = second_client.post(
            f"/source-videos/{uuid4()}/analysis/quote", json=_quote_body()
        )

        assert owned_by_someone_else.status_code == never_existed.status_code == 404
        assert owned_by_someone_else.json() == never_existed.json()

    def test_confirm_writes_nothing_for_the_intruder_when_refused(
        self,
        client,
        second_client,
        sign_in_as,
        make_account,
        sign_in_token,
        blob_store,
        media,
        drain,
        clean_database,
        queue,
    ):
        sign_in_as("owner@example.com")
        source_video_id = _make_ready_source_video(
            client, blob_store, media, drain, duration_seconds=600
        )

        intruder_id = make_account("intruder@example.com")
        token = sign_in_token("intruder@example.com")
        assert second_client.post("/auth/session", json={"token": token}).status_code == 200

        response = second_client.post(
            f"/source-videos/{source_video_id}/analysis/confirm", json=_confirm_body()
        )

        assert response.status_code == 404
        with clean_database.connection() as conn:
            assert api_store.balance_for_account(conn, account_id=intruder_id) == 0
            assert api_store.entries_for_account(conn, account_id=intruder_id) == []
            assert conn.execute("SELECT count(*) FROM analysis").fetchone()[0] == 0
        assert queue.bodies(kind="analysis") == []
