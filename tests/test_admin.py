"""KAN-99: the admin Jobs panel -- per-attempt cost, cost per source hour, retry, and the
idempotent whole-Analysis refund. The admin is an account flagged `is_admin`, set only by the
ops CLI (KAN-122)."""

import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import UUID

import psycopg
import pytest

from tests.fakes import _fixture_raw_candidate
from tests.test_segmentation import _retry_via_new_job_attempt
from vidrezo import ops
from vidrezo.api import store as api_store
from vidrezo.ports.segmentation import SegmentationResult

TEN_MINUTES = 600
PRICE = 10  # ceil(600s / 60)
GRANT = 500
ADMIN = "boss@example.com"
CREATOR = "creator@example.com"


@pytest.fixture
def admin(pool, make_account, sign_in_token, second_client):
    """`second_client` signed in as an admin granted by the ops CLI; returns its account id."""
    account_id = make_account(ADMIN)
    assert ops.run(pool, ["grant-admin", f"  {ADMIN.upper()}\t "]) == 0
    token = sign_in_token(ADMIN)
    assert second_client.post("/auth/session", json={"token": token}).status_code == 200
    return account_id


@pytest.fixture
def analyze(client, sign_in_as, grant_credits, blob_store, media, drain):
    """The creator (on `client`) confirms an Analysis of a ready 10-minute Source Video;
    returns (account_id, source_video_id, analysis_id), the Job queued."""
    state: dict[str, UUID] = {}

    def run(source_seconds: float = TEN_MINUTES) -> tuple[UUID, str, str]:
        if "account_id" not in state:
            state["account_id"] = sign_in_as(CREATOR)
            grant_credits(state["account_id"], GRANT)
        created = client.post(
            "/source-videos",
            json={
                "kind": "upload",
                "filename": "talk.mp4",
                "declared_bytes": 1000,
                "rights_attested": True,
            },
        ).json()
        blob_store.mark_parts_uploaded(created["upload"]["upload_id"], [1])
        media.probed_duration_seconds = source_seconds
        client.post(f"/source-videos/{created['id']}/complete")
        drain()
        confirmed = client.post(
            f"/source-videos/{created['id']}/analysis/confirm",
            json={"preset": "standard", "lo_seconds": 30, "hi_seconds": 180, "candidate_count": 5},
        )
        assert confirmed.status_code == 201
        return state["account_id"], created["id"], confirmed.json()["analysis_id"]

    return run


def _finds_nothing(segmentation) -> None:
    segmentation.responses = [SegmentationResult(candidates=[])]


def _finds_one(segmentation) -> None:
    segmentation.responses = [SegmentationResult(candidates=[_fixture_raw_candidate()])]


def _jobs(admin_client, kind: str | None = None) -> list[dict]:
    response = admin_client.get("/admin/jobs")
    assert response.status_code == 200
    return [job for job in response.json()["jobs"] if kind is None or job["kind"] == kind]


def _ledger(pool, account_id: UUID) -> list[tuple[str, int, str, str, str]]:
    """(kind, amount, actor, reference_type, reference_id), sorted."""
    with pool.connection() as conn:
        entries = api_store.entries_for_account(conn, account_id=account_id)
    return sorted(
        (kind, amount, actor, rt, str(ref) if ref else "")
        for _id, kind, amount, actor, rt, ref, _note, _at in entries
    )


def _admin_count(pool) -> int:
    with pool.connection() as conn:
        return conn.execute("SELECT count(*) FROM account WHERE is_admin").fetchone()[0]


def _refund(admin_client, analysis_id: str, **body):
    return admin_client.post(f"/admin/analyses/{analysis_id}/refund", json=body or None)


def _incomplete_upload(client, blob_store) -> dict:
    """An upload whose finalize always fails: S3 holds two of its three parts."""
    part_size = 8 * 1024 * 1024
    created = client.post(
        "/source-videos",
        json={
            "kind": "upload",
            "filename": "a.mp4",
            "declared_bytes": part_size * 2 + 1000,
            "rights_attested": True,
        },
    ).json()
    blob_store.mark_parts_uploaded(created["upload"]["upload_id"], [1, 2])
    return created


ADMIN_CONTRACTS = [
    ("get", "/admin/jobs"),
    ("get", "/admin/job-costs"),
    ("post", "/admin/jobs/00000000-0000-0000-0000-000000000000/retry"),
    ("post", "/admin/analyses/00000000-0000-0000-0000-000000000000/refund"),
]


class TestNoCreatorReachesAnAdminContract:
    @pytest.mark.parametrize(("method", "path"), ADMIN_CONTRACTS)
    def test_signed_out_is_401(self, client, clean_database, method, path):
        assert getattr(client, method)(path).status_code == 401

    @pytest.mark.parametrize(("method", "path"), ADMIN_CONTRACTS)
    def test_a_signed_in_creator_is_403(self, client, sign_in_as, admin, method, path):
        sign_in_as(CREATOR)

        assert getattr(client, method)(path).status_code == 403

    def test_a_fresh_account_is_not_an_admin(self, second_client, make_account, sign_in_token):
        make_account(ADMIN)
        second_client.post("/auth/session", json={"token": sign_in_token(ADMIN)})

        assert second_client.get("/admin/jobs").status_code == 403

    def test_revoking_takes_effect_on_the_next_request(self, pool, second_client, admin):
        assert ops.run(pool, ["revoke-admin", ADMIN]) == 0

        assert second_client.get("/admin/jobs").status_code == 403

    def test_config_never_carries_admin_identity(self, client, admin):
        body = client.get("/config").text

        assert ADMIN not in body.lower()
        assert "allowlist" not in body


class TestAdminIdentity:
    """KAN-122: admin is account state, written only by `python -m vidrezo.ops`."""

    def test_no_code_but_the_ops_cli_assigns_the_admin_flag(self):
        src = Path(ops.__file__).resolve().parent
        assigns = re.compile(r"\bis_admin\s*=(?!=)")
        writers = {
            path.relative_to(src).as_posix()
            for path in src.rglob("*.py")
            if assigns.search(path.read_text(encoding="utf-8"))
        }
        imports_ops = re.compile(
            r"^\s*(from vidrezo import .*\bops\b|from vidrezo\.ops\b|import vidrezo\.ops\b)",
            re.MULTILINE,
        )
        importers = {
            path.relative_to(src).as_posix()
            for path in src.rglob("*.py")
            if imports_ops.search(path.read_text(encoding="utf-8"))
        }

        assert writers == {"ops.py"}
        assert importers == set()

    def test_a_creator_asking_for_admin_in_any_payload_stays_a_creator(
        self, client, create_invite_link, mailer, drain
    ):
        link_id = create_invite_link()
        redeemed = client.post(
            f"/invite/{link_id}/redeem",
            json={"email": CREATOR, "is_admin": True, "role": "admin"},
        )
        assert redeemed.status_code == 200
        assert client.get("/admin/jobs").status_code == 403

        client.post("/auth/magic-link", json={"email": CREATOR, "is_admin": True})
        drain()
        token = mailer.sent[-1].body.split("?token=")[1].split()[0]
        signed_in = client.post("/auth/session", json={"token": token, "is_admin": True})
        assert signed_in.status_code == 200
        assert client.get("/admin/jobs").status_code == 403

    def test_granting_an_unknown_address_fails_and_grants_nothing(
        self, pool, make_account, clean_database
    ):
        make_account(CREATOR)

        assert ops.run(pool, ["grant-admin", "nobody@example.com"]) != 0
        assert _admin_count(pool) == 0

    def test_granting_a_suspended_account_fails_and_grants_nothing(self, pool, make_account):
        account_id = make_account(ADMIN)
        with pool.connection() as conn:
            conn.execute("UPDATE account SET status = 'suspended' WHERE id = %s", (account_id,))

        assert ops.run(pool, ["grant-admin", ADMIN]) != 0
        assert _admin_count(pool) == 0

    def test_revoking_a_suspended_admin_keeps_it_revoked_on_reactivation(
        self, pool, second_client, admin
    ):
        with pool.connection() as conn:
            conn.execute("UPDATE account SET status = 'suspended' WHERE id = %s", (admin,))

        assert ops.run(pool, ["revoke-admin", ADMIN]) == 0
        with pool.connection() as conn:
            conn.execute("UPDATE account SET status = 'active' WHERE id = %s", (admin,))
        assert _admin_count(pool) == 0

    def test_granting_twice_is_harmless(self, pool, second_client, admin):
        assert ops.run(pool, ["grant-admin", ADMIN]) == 0

        assert second_client.get("/admin/jobs").status_code == 200


class TestJobsList:
    def test_one_row_per_attempt_with_kind_status_timings_error_and_vendor_cost(
        self, analyze, drain, second_client, admin, transcription, segmentation, clock
    ):
        transcription.fail_on_calls = {1}
        _account_id, _sv, failed_id = analyze()
        clock.advance(5)
        drain()
        _finds_one(segmentation)
        [failed] = _jobs(second_client, "analysis")
        second_client.post(f"/admin/jobs/{failed['id']}/retry")
        drain()

        rows = _jobs(second_client, "analysis")

        assert [(r["attempt"], r["status"]) for r in rows] == [(2, "succeeded"), (1, "failed")]
        retry, first = rows
        assert first["error"] == "vendor returned 503"
        assert first["vendor_cost_microcents"] == 0  # the first chunk raised; nothing paid
        assert retry["vendor_cost_microcents"] == transcription.vendor_cost_microcents
        assert first["queued_at"] and first["started_at"] and first["finished_at"]
        assert first["took_seconds"] == 0
        assert first["account_email"] == CREATOR
        assert first["analysis"]["id"] == failed_id
        assert first["retryable"] is False  # attempt 2 supersedes it
        assert {r["kind"] for r in _jobs(second_client)} >= {"mail", "import", "analysis"}


class TestCostPerSourceHour:
    def test_job_costs_aggregate_to_a_measured_cost_per_source_hour(
        self, analyze, drain, second_client, admin, transcription, config
    ):
        analyze(TEN_MINUTES)
        analyze(TEN_MINUTES * 2)
        drain()
        attempts = _jobs(second_client)

        body = second_client.get("/admin/job-costs").json()

        spent = sum(a["vendor_cost_microcents"] for a in attempts)
        assert spent > 0
        assert sum(job["vendor_cost_microcents"] for job in body["jobs"]) == spent
        assert body["totals"]["vendor_cost_microcents"] == spent
        assert body["totals"]["source_seconds"] == TEN_MINUTES * 3
        assert body["totals"]["cost_per_source_hour_microcents"] == round(
            spent / (TEN_MINUTES * 3 / 3600)
        )
        assert (
            body["modelled_cost_per_source_hour_microcents"]
            == config.public["admin"]["modelled_cost_per_source_hour_microcents"]
        )

    def test_a_job_s_cost_sums_every_attempt(
        self, analyze, drain, second_client, admin, transcription, segmentation
    ):
        _finds_nothing(segmentation)
        analyze()
        drain()
        _finds_one(segmentation)
        [failed] = _jobs(second_client, "analysis")
        second_client.post(f"/admin/jobs/{failed['id']}/retry")
        drain()
        attempts = _jobs(second_client, "analysis")

        [job] = [
            j
            for j in second_client.get("/admin/job-costs").json()["jobs"]
            if j["kind"] == "analysis"
        ]

        assert job["attempts"] == 2
        assert job["vendor_cost_microcents"] == sum(a["vendor_cost_microcents"] for a in attempts)

    def test_no_analysed_hours_reports_no_rate(self, second_client, admin):
        totals = second_client.get("/admin/job-costs").json()["totals"]

        assert totals["cost_per_source_hour_microcents"] is None

    def test_hours_count_once_per_analysis_a_creator_started_not_per_source_video(
        self, analyze, client, drain, second_client, admin
    ):
        _account_id, source_video_id, _first = analyze()
        again = client.post(
            f"/source-videos/{source_video_id}/analysis/confirm",
            json={"preset": "standard", "lo_seconds": 40, "hi_seconds": 180, "candidate_count": 5},
        )
        assert again.status_code == 201
        drain()

        totals = second_client.get("/admin/job-costs").json()["totals"]

        assert totals["source_seconds"] == TEN_MINUTES * 2
        assert totals["cost_per_source_hour_microcents"] == round(
            totals["vendor_cost_microcents"] / (TEN_MINUTES * 2 / 3600)
        )

    def test_a_retry_adds_no_hours_it_reuses_the_transcript(
        self, analyze, drain, second_client, admin, segmentation
    ):
        _finds_nothing(segmentation)
        analyze()
        drain()
        _finds_one(segmentation)
        [failed] = _jobs(second_client, "analysis")
        second_client.post(f"/admin/jobs/{failed['id']}/retry")
        drain()

        assert second_client.get("/admin/job-costs").json()["totals"]["source_seconds"] == (
            TEN_MINUTES
        )


class TestSegmentationCostIsRecordedPerAttempt:
    """KAN-123: every billed Segmentation call -- generator, critic, malformed re-ask --
    lands on the attempt that made it; copied or already-finished work adds nothing."""

    SEGMENT = 1_300
    CRITIQUE = 700

    def test_an_attempt_costs_its_transcription_plus_its_segmentation(
        self, analyze, drain, second_client, admin, transcription, segmentation
    ):
        segmentation.vendor_cost_microcents = self.SEGMENT
        analyze()
        drain()

        [attempt] = _jobs(second_client, "analysis")

        assert segmentation.calls
        assert attempt["vendor_cost_microcents"] == (
            transcription.vendor_cost_microcents * len(transcription.calls)
            + self.SEGMENT * len(segmentation.calls)
        )
        assert (
            second_client.get("/admin/job-costs").json()["totals"]["vendor_cost_microcents"]
            == attempt["vendor_cost_microcents"]
        )

    def test_each_critic_call_is_recorded_when_the_critic_is_on(
        self, analyze, drain, second_client, admin, transcription, segmentation, config
    ):
        config.server["segmentation"]["critic_enabled"] = True
        segmentation.vendor_cost_microcents = self.SEGMENT
        segmentation.critique_vendor_cost_microcents = self.CRITIQUE
        analyze()
        drain()

        [attempt] = _jobs(second_client, "analysis")

        assert segmentation.critique_calls
        assert attempt["vendor_cost_microcents"] == (
            transcription.vendor_cost_microcents * len(transcription.calls)
            + self.SEGMENT * len(segmentation.calls)
            + self.CRITIQUE * len(segmentation.critique_calls)
        )

    def test_a_malformed_response_that_was_re_asked_is_still_paid_for(
        self, analyze, drain, second_client, admin, transcription, segmentation
    ):
        segmentation.vendor_cost_microcents = self.SEGMENT
        segmentation.malformed_on_calls = {1}
        analyze()
        drain()

        [attempt] = _jobs(second_client, "analysis")

        assert len(segmentation.calls) == 2
        assert attempt["vendor_cost_microcents"] == (
            transcription.vendor_cost_microcents * len(transcription.calls) + self.SEGMENT * 2
        )

    def test_a_failed_attempt_keeps_what_it_paid_before_the_transport_error(
        self, analyze, drain, second_client, admin, transcription, segmentation
    ):
        segmentation.vendor_cost_microcents = self.SEGMENT
        segmentation.fail_on_calls = {2}
        analyze(55 * 60)  # two transcript chunks, so two Segmentation calls
        drain()

        [attempt] = _jobs(second_client, "analysis")

        assert attempt["status"] == "failed"
        assert attempt["vendor_cost_microcents"] == (
            transcription.vendor_cost_microcents * len(transcription.calls) + self.SEGMENT
        )

    def test_a_retry_pays_for_its_own_segmentation_but_not_the_copied_transcript(
        self, analyze, drain, second_client, admin, transcription, segmentation
    ):
        segmentation.vendor_cost_microcents = self.SEGMENT
        _finds_nothing(segmentation)
        analyze()
        drain()
        _finds_one(segmentation)
        [failed] = _jobs(second_client, "analysis")
        transcribed_before = len(transcription.calls)
        segmented_before = len(segmentation.calls)
        second_client.post(f"/admin/jobs/{failed['id']}/retry")
        drain()

        retry, _first = _jobs(second_client, "analysis")

        assert len(transcription.calls) == transcribed_before
        assert retry["vendor_cost_microcents"] == self.SEGMENT * (
            len(segmentation.calls) - segmented_before
        )

    def test_rerunning_a_finished_segmentation_adds_nothing(
        self, analyze, drain, second_client, admin, segmentation, clean_database, ports
    ):
        segmentation.vendor_cost_microcents = self.SEGMENT
        _account_id, source_video_id, analysis_id = analyze()
        drain()
        _retry_via_new_job_attempt(
            clean_database, ports, analysis_id=UUID(analysis_id), source_video_id=source_video_id
        )
        drain()

        rerun, _first = _jobs(second_client, "analysis")

        assert rerun["status"] == "succeeded"
        assert rerun["vendor_cost_microcents"] == 0


class TestRetry:
    def test_retrying_a_failed_analysis_records_a_new_attempt_charged_by_the_admin(
        self, analyze, drain, second_client, admin, segmentation, clean_database
    ):
        _finds_nothing(segmentation)
        account_id, _sv, failed_id = analyze()
        drain()
        _finds_one(segmentation)
        [failed] = _jobs(second_client, "analysis")

        response = second_client.post(f"/admin/jobs/{failed['id']}/retry")
        drain()

        assert response.status_code == 201
        assert response.json()["attempt"] == 2
        retry_id = response.json()["analysis_id"]
        assert [r["status"] for r in _jobs(second_client, "analysis")] == ["succeeded", "failed"]
        assert _ledger(clean_database, account_id) == sorted(
            [
                ("grant", GRANT, "test:arrange", "admin_note", ""),
                ("charge", -PRICE, "system:analysis_confirm", "analysis", failed_id),
                ("refund", PRICE, "system:job_runner", "analysis", failed_id),
                ("charge", -PRICE, f"admin:{admin}", "analysis", retry_id),
            ]
        )

    def test_the_admin_retries_even_after_the_creator_s_retry_cta_is_withdrawn(
        self, analyze, drain, client, second_client, admin, segmentation
    ):
        _finds_nothing(segmentation)
        _account_id, source_video_id, first_id = analyze()
        drain()
        client.post(f"/source-videos/{source_video_id}/analysis/{first_id}/retry")
        drain()  # second consecutive zero: the creator's CTA is withdrawn
        latest = _jobs(second_client, "analysis")[0]

        response = second_client.post(f"/admin/jobs/{latest['id']}/retry")

        assert response.status_code == 201
        assert response.json()["attempt"] == 3

    def test_pressing_retry_twice_makes_one_attempt_and_one_charge(
        self, analyze, drain, second_client, admin, segmentation, clean_database
    ):
        _finds_nothing(segmentation)
        account_id, _sv, _failed_id = analyze()
        drain()
        [failed] = _jobs(second_client, "analysis")

        first = second_client.post(f"/admin/jobs/{failed['id']}/retry")
        second = second_client.post(f"/admin/jobs/{failed['id']}/retry")

        assert first.json()["job_id"] == second.json()["job_id"]
        assert len(_jobs(second_client, "analysis")) == 2
        charges = [e for e in _ledger(clean_database, account_id) if e[0] == "charge"]
        assert len(charges) == 2  # the original and one retry

    def test_retrying_a_failed_import_records_a_new_attempt_that_can_succeed(
        self, client, sign_in_as, source_fetch, drain, second_client, admin
    ):
        sign_in_as(CREATOR)
        created = client.post(
            "/source-videos",
            json={
                "kind": "import",
                "platform": "youtube",
                "url": "https://youtube.com/watch?v=abc123",
                "rights_attested": True,
            },
        ).json()

        def fetch_down(**kwargs):
            raise RuntimeError("platform timed out")

        source_fetch.fetch = fetch_down
        drain()
        del source_fetch.fetch  # a transient failure: back to the fake's own
        [failed] = _jobs(second_client, "import")

        response = second_client.post(f"/admin/jobs/{failed['id']}/retry")
        drain()

        assert failed["retryable"] is True
        assert response.status_code == 201
        assert [(r["attempt"], r["status"]) for r in _jobs(second_client, "import")] == [
            (2, "succeeded"),
            (1, "failed"),
        ]
        assert client.get(f"/source-videos/{created['id']}").json()["stage"] == "ready"

    def test_a_job_that_did_not_fail_is_not_retried(self, analyze, drain, second_client, admin):
        analyze()
        drain()
        [succeeded] = _jobs(second_client, "analysis")

        response = second_client.post(f"/admin/jobs/{succeeded['id']}/retry")

        assert response.status_code == 409
        assert len(_jobs(second_client, "analysis")) == 1

    def test_a_failed_mail_job_is_not_retryable_from_the_panel(
        self, client, make_account, mailer, drain, second_client, admin, config
    ):
        make_account(CREATOR)
        mailer.fail_with = RuntimeError("smtp down")
        client.post("/auth/magic-link", json={"email": CREATOR})
        drain()
        failed = next(j for j in _jobs(second_client, "mail") if j["status"] == "failed")

        response = second_client.post(f"/admin/jobs/{failed['id']}/retry")

        assert failed["retryable"] is False
        assert response.status_code == 409
        assert response.json()["detail"] == config.public["copy"]["admin"]["retry_kind_unsupported"]

    def test_an_unknown_job_is_404(self, second_client, admin):
        response = second_client.post("/admin/jobs/00000000-0000-0000-0000-000000000000/retry")

        assert response.status_code == 404

    def test_an_analysis_job_whose_analysis_is_gone_is_404_not_500(
        self, analyze, drain, second_client, admin, segmentation, clean_database, config
    ):
        _finds_nothing(segmentation)
        _account_id, _sv, analysis_id = analyze()
        drain()
        [failed] = _jobs(second_client, "analysis")
        with clean_database.connection() as conn:
            conn.execute("DELETE FROM analysis WHERE id = %s", (analysis_id,))

        response = second_client.post(f"/admin/jobs/{failed['id']}/retry")

        assert response.status_code == 404
        assert response.json()["detail"] == config.public["copy"]["admin"]["retry_target_gone"]

    def test_an_import_job_whose_source_video_is_gone_is_404_not_500(
        self, client, sign_in_as, blob_store, drain, second_client, admin, clean_database
    ):
        sign_in_as(CREATOR)
        created = _incomplete_upload(client, blob_store)
        client.post(f"/source-videos/{created['id']}/complete")
        drain()
        [failed] = _jobs(second_client, "import")
        with clean_database.connection() as conn:
            conn.execute("DELETE FROM source_video WHERE id = %s", (created["id"],))

        response = second_client.post(f"/admin/jobs/{failed['id']}/retry")

        assert response.status_code == 404
        assert _jobs(second_client, "import") == [
            {**failed, "source_video_id": None, "account_email": None}
        ]

    def test_the_admin_retries_an_import_past_the_creator_s_attempt_cap(
        self, client, sign_in_as, blob_store, drain, second_client, admin, config
    ):
        """KAN-112's cap binds the creator's /complete; the admin is an explicit override."""
        config.server["source_video"]["max_import_attempts"] = 1
        sign_in_as(CREATOR)
        created = _incomplete_upload(client, blob_store)
        client.post(f"/source-videos/{created['id']}/complete")
        drain()

        refused = client.post(f"/source-videos/{created['id']}/complete")
        [failed] = _jobs(second_client, "import")
        retried = second_client.post(f"/admin/jobs/{failed['id']}/retry")

        assert refused.status_code == 409
        assert retried.status_code == 201
        assert retried.json()["attempt"] == 2


class TestRefund:
    def test_a_successful_analysis_is_refunded_once_in_full_by_the_admin(
        self, analyze, drain, client, second_client, admin, clean_database
    ):
        account_id, _sv, analysis_id = analyze()
        drain()

        response = _refund(second_client, analysis_id)

        assert response.status_code == 200
        assert response.json()["refunded"] is True
        assert response.json()["amount"] == PRICE
        refunds = [e for e in _ledger(clean_database, account_id) if e[0] == "refund"]
        assert refunds == [("refund", PRICE, f"admin:{admin}", "analysis", analysis_id)]
        assert client.get("/account").json()["balance"] == GRANT

    def test_pressing_refund_many_times_issues_exactly_one_refund(
        self, analyze, drain, second_client, admin, clean_database
    ):
        account_id, _sv, analysis_id = analyze()
        drain()

        responses = [_refund(second_client, analysis_id) for _ in range(3)]
        with ThreadPoolExecutor(max_workers=4) as pool:
            responses += list(pool.map(lambda _: _refund(second_client, analysis_id), range(4)))

        assert {r.status_code for r in responses} == {200}
        assert sum(r.json()["refunded"] for r in responses) == 1
        assert [e for e in _ledger(clean_database, account_id) if e[0] == "refund"] == [
            ("refund", PRICE, f"admin:{admin}", "analysis", analysis_id)
        ]

    def test_an_automatically_refunded_failure_is_not_refunded_again(
        self, analyze, drain, second_client, admin, segmentation, clean_database
    ):
        _finds_nothing(segmentation)
        account_id, _sv, analysis_id = analyze()
        drain()

        response = _refund(second_client, analysis_id)

        assert response.json()["refunded"] is False
        assert len([e for e in _ledger(clean_database, account_id) if e[0] == "refund"]) == 1

    def test_no_partial_refund_is_accepted(
        self, analyze, drain, second_client, admin, clean_database
    ):
        account_id, _sv, analysis_id = analyze()
        drain()

        response = _refund(second_client, analysis_id, amount=3)

        assert response.status_code == 422
        assert [e for e in _ledger(clean_database, account_id) if e[0] == "refund"] == []

    def test_a_running_analysis_is_not_refunded(
        self, analyze, second_client, admin, clean_database
    ):
        account_id, _sv, analysis_id = analyze()  # confirmed, not yet drained

        response = _refund(second_client, analysis_id)

        assert response.status_code == 409
        assert [e for e in _ledger(clean_database, account_id) if e[0] == "refund"] == []

    def test_the_jobs_list_shows_the_refund(self, analyze, drain, second_client, admin):
        _account_id, _sv, analysis_id = analyze()
        drain()
        [before] = _jobs(second_client, "analysis")
        _refund(second_client, analysis_id)
        [after] = _jobs(second_client, "analysis")

        assert (before["analysis"]["refundable"], after["analysis"]["refundable"]) == (
            True,
            False,
        )
        assert after["analysis"]["refunded"] is True

    def test_an_unknown_analysis_is_404(self, second_client, admin):
        response = _refund(second_client, "00000000-0000-0000-0000-000000000000")

        assert response.status_code == 404


class TestNoPartialRefundReachesTheLedger:
    def test_the_database_refuses_a_refund_that_is_not_the_whole_charge(
        self, analyze, drain, clean_database, ports, config
    ):
        account_id, _sv, analysis_id = analyze()
        drain()

        for amount in (PRICE - 1, PRICE + 1):
            with clean_database.connection() as conn:
                conn.autocommit = False
                with pytest.raises(psycopg.errors.DatabaseError) as refused:
                    api_store.insert_credit_entry(
                        conn,
                        account_id=account_id,
                        kind="refund",
                        amount=amount,
                        actor="admin:ops",
                        reference_type="analysis",
                        reference_id=UUID(analysis_id),
                        note="partial",
                        now=ports.clock.now(),
                        config=config,
                    )
                assert refused.value.sqlstate == "VR003"
                conn.rollback()

        assert [e for e in _ledger(clean_database, account_id) if e[0] == "refund"] == []
