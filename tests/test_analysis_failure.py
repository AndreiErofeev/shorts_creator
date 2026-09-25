"""KAN-96: an Analysis that ends with zero usable Candidates fails and refunds itself,
exactly once; a retry is a new Analysis, charged again."""

import dataclasses
from uuid import UUID

import psycopg
import pytest

from tests.fakes import _fixture_raw_candidate
from vidrezo.api import store as api_store
from vidrezo.api.routes.analysis import retry_analysis
from vidrezo.jobs.runner import JobRunner
from vidrezo.ports import QueueMessage
from vidrezo.ports.segmentation import SegmentationResult

TEN_MINUTES = 600
PRICE = 10  # ceil(600s / 60)
GRANT = 500


def _ready_source_video(client, blob_store, media, drain) -> str:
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
    media.probed_duration_seconds = TEN_MINUTES
    client.post(f"/source-videos/{created['id']}/complete")
    drain()
    return created["id"]


def _confirm(client, source_video_id: str):
    body = {"preset": "standard", "lo_seconds": 30, "hi_seconds": 180, "candidate_count": 5}
    return client.post(f"/source-videos/{source_video_id}/analysis/confirm", json=body)


@pytest.fixture
def runner(clean_database, ports, config):
    return JobRunner(pool=clean_database, ports=ports, config=config)


@pytest.fixture
def analyze(client, sign_in_as, grant_credits, blob_store, media, drain):
    """Signs in with GRANT Credits and confirms an Analysis of a ready 10-minute Source
    Video; returns (account_id, source_video_id, analysis_id), the Job queued."""

    def run() -> tuple[UUID, str, str]:
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, GRANT)
        source_video_id = _ready_source_video(client, blob_store, media, drain)
        confirmed = _confirm(client, source_video_id)
        assert confirmed.status_code == 201
        return account_id, source_video_id, confirmed.json()["analysis_id"]

    return run


def _ledger(pool, account_id: UUID) -> list[tuple[str, int, str, str]]:
    """(kind, amount, actor, reference_id), sorted: entries written under one fake-clock
    instant share a created_at, so their order is not something to assert on."""
    with pool.connection() as conn:
        entries = api_store.entries_for_account(conn, account_id=account_id)
    return sorted(
        (kind, amount, actor, str(ref) if ref else "")
        for _id, kind, amount, actor, _rt, ref, _note, _at in entries
    )


def _refunds(pool, account_id: UUID) -> list[tuple[str, int, str, str]]:
    return [entry for entry in _ledger(pool, account_id) if entry[0] == "refund"]


def _balance(client) -> int:
    return client.get("/account").json()["balance"]


def _read(client, source_video_id: str, analysis_id: str) -> dict:
    response = client.get(f"/source-videos/{source_video_id}/analysis/{analysis_id}/candidates")
    assert response.status_code == 200
    return response.json()


def _retry(client, source_video_id: str, analysis_id: str):
    return client.post(f"/source-videos/{source_video_id}/analysis/{analysis_id}/retry")


def _finds_nothing(segmentation) -> None:
    segmentation.responses = [SegmentationResult(candidates=[])]


def _finds_one(segmentation) -> None:
    segmentation.responses = [SegmentationResult(candidates=[_fixture_raw_candidate()])]


class TestZeroUsableCandidatesFailsAndRefunds:
    def test_the_analysis_fails_and_exactly_one_refund_reverses_its_charge(
        self, analyze, drain, client, clean_database, segmentation
    ):
        _finds_nothing(segmentation)
        account_id, source_video_id, analysis_id = analyze()

        drain()

        assert _refunds(clean_database, account_id) == [
            ("refund", PRICE, "system:job_runner", analysis_id)
        ]
        assert _balance(client) == GRANT
        read = _read(client, source_video_id, analysis_id)
        assert read["state"] == "failed"
        assert read["returned_count"] == 0

    def test_a_job_that_dies_also_ends_with_zero_candidates_and_refunds(
        self, analyze, drain, client, clean_database, transcription, queue
    ):
        transcription.fail_on_calls = {1}
        account_id, source_video_id, analysis_id = analyze()

        drain()

        assert len(queue.dead_lettered) == 1
        assert len(_refunds(clean_database, account_id)) == 1
        assert _read(client, source_video_id, analysis_id)["state"] == "failed"

    def test_a_successful_analysis_writes_no_refund(self, analyze, drain, client, clean_database):
        account_id, source_video_id, analysis_id = analyze()

        drain()

        assert _refunds(clean_database, account_id) == []
        assert _read(client, source_video_id, analysis_id)["state"] == "succeeded"
        assert _balance(client) == GRANT - PRICE


class TestExactlyOneRefundIsTheDatabasesCall:
    """F14: the task and the DLQ redrive both observe one failure. The second observer's
    Refund is refused by a uniqueness constraint, not skipped by an `if`."""

    def test_the_same_failure_delivered_twice_leaves_one_refund(
        self, analyze, drain, runner, clean_database, transcription, queue
    ):
        transcription.fail_on_calls = {1}
        account_id, _source_video_id, _analysis_id = analyze()
        drain()  # the task observes the failure and dead-letters the message
        queue.duplicate_dead_letters()  # the DLQ delivers it twice

        settled = runner.drain_dead_letters()

        assert settled == 2  # both deliveries reached the refund write
        assert len(_refunds(clean_database, account_id)) == 1

    def test_a_second_refund_for_one_analysis_is_refused_by_the_database(
        self, analyze, drain, clean_database, segmentation, ports, config
    ):
        _finds_nothing(segmentation)
        account_id, _source_video_id, analysis_id = analyze()
        drain()

        # Past every application path: a raw ledger write, even an admin's.
        with clean_database.connection() as conn:
            with pytest.raises(psycopg.errors.UniqueViolation):
                api_store.insert_credit_entry(
                    conn,
                    account_id=account_id,
                    kind="refund",
                    amount=PRICE,
                    actor="admin:ops",
                    reference_type="analysis",
                    reference_id=UUID(analysis_id),
                    note="a second refund",
                    now=ports.clock.now(),
                    config=config,
                )


class TestWhatStillSucceeds:
    """Failure has one definition: zero usable Candidates. Anything short of that
    succeeds and refunds nothing."""

    def test_a_critic_error_still_succeeds(
        self, analyze, clean_database, ports, config, segmentation, client
    ):
        config.server["segmentation"]["critic_enabled"] = True
        segmentation.critique_fail_on_calls = {1}
        account_id, source_video_id, analysis_id = analyze()

        JobRunner(pool=clean_database, ports=ports, config=config).drain()

        assert _read(client, source_video_id, analysis_id)["state"] == "succeeded"
        assert _refunds(clean_database, account_id) == []

    def test_guard_dropped_candidates_still_succeed(
        self, analyze, drain, clean_database, segmentation, client
    ):
        duplicate = dataclasses.replace(_fixture_raw_candidate(), score=40)
        segmentation.responses = [
            SegmentationResult(candidates=[_fixture_raw_candidate(), duplicate])
        ]
        account_id, source_video_id, analysis_id = analyze()

        drain()

        read = _read(client, source_video_id, analysis_id)
        assert read["returned_count"] == 1  # the overlap guard dropped the duplicate
        assert read["state"] == "succeeded"
        assert _refunds(clean_database, account_id) == []

    def test_a_retried_malformed_response_still_succeeds_and_writes_nothing(
        self, analyze, drain, clean_database, segmentation, client
    ):
        segmentation.malformed_on_calls = {1}
        account_id, source_video_id, analysis_id = analyze()

        drain()

        assert _read(client, source_video_id, analysis_id)["state"] == "succeeded"
        # The in-attempt retry is invisible in the ledger: the grant and one charge.
        assert [kind for kind, *_ in _ledger(clean_database, account_id)] == [
            "charge",
            "grant",
        ]


class TestAutomaticRetriesWriteNoLedgerEntry:
    def test_a_redelivered_message_writes_nothing(
        self, analyze, drain, clean_database, segmentation, queue
    ):
        _finds_nothing(segmentation)
        account_id, _source_video_id, _analysis_id = analyze()
        [body] = queue.bodies(kind="analysis")
        drain()
        before = _ledger(clean_database, account_id)

        queue.enqueue(body)  # SQS at-least-once: the same message again
        drain()

        assert _ledger(clean_database, account_id) == before


class TestOnlyTheJobRunnerWritesTheFailure:
    def test_a_handler_cannot_write_the_failure_or_its_refund(
        self, analyze, clean_database, ports, config
    ):
        refusals: list[str] = []

        def handler_that_decides_for_itself(context):
            analysis_id = context.payload["analysis_id"]
            attempts = [
                (
                    "UPDATE analysis SET state = 'failed', failure_reason = 'no_candidates'"
                    " WHERE id = %s",
                    (analysis_id,),
                ),
                (
                    "INSERT INTO credit_entry (id, account_id, kind, amount, actor,"
                    " reference_type, reference_id, note, created_at)"
                    " SELECT gen_random_uuid(), account_id, 'refund', 10, 'system:worker',"
                    " 'analysis', id, 'self-refund', now() FROM analysis WHERE id = %s",
                    (analysis_id,),
                ),
            ]
            for sql, params in attempts:
                try:
                    context.conn.execute(sql, params)
                except psycopg.DatabaseError as error:
                    refusals.append(error.sqlstate)
                context.conn.rollback()

        account_id, _source_video_id, _analysis_id = analyze()
        runner = JobRunner(
            pool=clean_database,
            ports=ports,
            config=config,
            handlers={"analysis": handler_that_decides_for_itself},
        )

        runner.drain()

        assert refusals == ["VR002", "VR002"]
        # The runner, seeing zero Candidates, wrote the one Refund itself.
        assert [actor for _k, _a, actor, _r in _refunds(clean_database, account_id)] == [
            "system:job_runner"
        ]


class TestARetryIsANewChargedAnalysis:
    def test_the_retry_is_a_new_analysis_with_a_new_charge_and_the_failure_nets_to_zero(
        self, analyze, drain, client, clean_database, segmentation, clock
    ):
        _finds_nothing(segmentation)
        account_id, source_video_id, failed_id = analyze()
        drain()
        _finds_one(segmentation)
        clock.advance(1)

        retried = _retry(client, source_video_id, failed_id)
        drain()

        assert retried.status_code == 201
        retry_id = retried.json()["analysis_id"]
        assert retry_id != failed_id
        assert retried.json()["credits_charged"] == PRICE
        ledger = _ledger(clean_database, account_id)
        assert sorted((kind, amount, ref) for kind, amount, _actor, ref in ledger) == sorted(
            [
                ("grant", GRANT, ""),
                ("charge", -PRICE, failed_id),
                ("refund", PRICE, failed_id),
                ("charge", -PRICE, retry_id),
            ]
        )
        assert _balance(client) == GRANT - PRICE
        assert _read(client, source_video_id, retry_id)["state"] == "succeeded"

    def test_reconfirming_the_same_parameters_after_a_failure_is_a_charged_retry(
        self, analyze, drain, client, clean_database, segmentation, clock
    ):
        _finds_nothing(segmentation)
        account_id, source_video_id, failed_id = analyze()
        drain()
        clock.advance(1)

        again = _confirm(client, source_video_id)

        assert again.json()["analysis_id"] != failed_id
        assert again.json()["credits_charged"] == PRICE
        assert _balance(client) == GRANT - PRICE

    def test_a_double_submitted_retry_charges_once(
        self, analyze, drain, client, clean_database, segmentation, clock
    ):
        _finds_nothing(segmentation)
        account_id, source_video_id, failed_id = analyze()
        drain()
        clock.advance(1)

        first = _retry(client, source_video_id, failed_id)
        second = _retry(client, source_video_id, failed_id)

        assert second.status_code == 201
        assert second.json()["analysis_id"] == first.json()["analysis_id"]
        assert second.json()["credits_charged"] == 0
        assert _balance(client) == GRANT - PRICE

    def test_only_a_failed_analysis_can_be_retried(self, analyze, drain, client, config):
        _account_id, source_video_id, analysis_id = analyze()
        drain()  # succeeds

        response = _retry(client, source_video_id, analysis_id)

        assert response.status_code == 409
        assert response.json()["detail"] == config.public["copy"]["analysis"]["retry_not_available"]

    def test_the_retry_does_not_pay_for_transcription_again(
        self, analyze, drain, client, segmentation, transcription, clock
    ):
        _finds_nothing(segmentation)
        _account_id, source_video_id, failed_id = analyze()
        drain()
        paid_calls = len(transcription.calls)
        clock.advance(1)

        _retry(client, source_video_id, failed_id)
        drain()

        assert len(transcription.calls) == paid_calls

    def test_deleting_the_failure_keeps_its_retry(
        self, analyze, drain, client, clean_database, segmentation, clock
    ):
        _finds_nothing(segmentation)
        _account_id, source_video_id, failed_id = analyze()
        drain()
        _finds_one(segmentation)
        clock.advance(1)
        retry_id = _retry(client, source_video_id, failed_id).json()["analysis_id"]
        drain()

        with clean_database.connection() as conn:
            conn.execute("DELETE FROM analysis WHERE id = %s", (UUID(failed_id),))

        assert _read(client, source_video_id, retry_id)["returned_count"] == 1

    def test_another_account_cannot_retry_it(
        self, analyze, drain, client, second_client, make_account, sign_in_token, segmentation
    ):
        _finds_nothing(segmentation)
        _account_id, source_video_id, failed_id = analyze()
        drain()
        make_account("other@example.com")
        second_client.post("/auth/session", json={"token": sign_in_token("other@example.com")})

        response = _retry(second_client, source_video_id, failed_id)

        assert response.status_code == 404


class TestTheRetryCtaIsWithdrawnAfterRepeatedZeroCandidateAnalyses:
    def _fail_twice(self, analyze, drain, client, segmentation, clock) -> tuple[str, str, str]:
        _finds_nothing(segmentation)
        _account_id, source_video_id, first_id = analyze()
        drain()
        clock.advance(1)
        second_id = _retry(client, source_video_id, first_id).json()["analysis_id"]
        drain()
        return source_video_id, first_id, second_id

    def test_the_first_failure_leads_with_the_retry_cta(
        self, analyze, drain, client, segmentation, config
    ):
        _finds_nothing(segmentation)
        _account_id, source_video_id, analysis_id = analyze()
        drain()

        failure = _read(client, source_video_id, analysis_id)["failure"]

        copy = config.public["copy"]["analysis"]
        assert failure["note"] == copy["failed_refunded"]
        assert failure["retry_cta"] == copy["retry_cta"]
        assert failure["statement"] is None

    def test_the_second_consecutive_one_replaces_it_with_a_plain_statement(
        self, analyze, drain, client, segmentation, clock, config
    ):
        source_video_id, _first_id, second_id = self._fail_twice(
            analyze, drain, client, segmentation, clock
        )

        failure = _read(client, source_video_id, second_id)["failure"]
        refused = _retry(client, source_video_id, second_id)

        copy = config.public["copy"]["analysis"]
        assert failure["retry_cta"] is None
        assert failure["statement"] == copy["retry_withdrawn"]
        assert refused.status_code == 409
        assert refused.json()["detail"] == copy["retry_withdrawn"]
        assert _balance(client) == GRANT  # both refunded

    def test_the_threshold_is_config(self, analyze, drain, client, segmentation, clock, config):
        config.server["analysis"]["retry_cta_withdrawn_after_zero_candidate"] = 3
        source_video_id, _first_id, second_id = self._fail_twice(
            analyze, drain, client, segmentation, clock
        )

        failure = _read(client, source_video_id, second_id)["failure"]

        assert failure["retry_cta"] == config.public["copy"]["analysis"]["retry_cta"]

    def test_a_job_that_died_says_nothing_about_the_source_and_does_not_count(
        self, analyze, drain, client, segmentation, clock, config
    ):
        segmentation.fail_on_calls = {1, 2}
        _account_id, source_video_id, first_id = analyze()
        drain()
        clock.advance(1)
        second_id = _retry(client, source_video_id, first_id).json()["analysis_id"]
        drain()

        failure = _read(client, source_video_id, second_id)["failure"]

        assert failure["retry_cta"] == config.public["copy"]["analysis"]["retry_cta"]

    def test_the_admin_path_is_not_stopped_by_the_withdrawn_cta(
        self, analyze, drain, client, segmentation, clock, clean_database, ports, config
    ):
        source_video_id, _first_id, second_id = self._fail_twice(
            analyze, drain, client, segmentation, clock
        )
        clock.advance(1)

        retried = retry_analysis(
            pool=clean_database,
            ports=ports,
            config=config,
            analysis_id=UUID(second_id),
            actor="admin:ops",
            honour_withdrawn_cta=False,
        )

        assert retried["credits_charged"] == PRICE
        assert _read(client, source_video_id, retried["analysis_id"])["state"] == "confirmed"


class TestTheDeadLetterQueue:
    def test_a_message_past_its_redrive_policy_still_refunds_exactly_once(
        self, analyze, runner, clean_database, client, queue
    ):
        queue.max_receive_count = 2
        account_id, source_video_id, analysis_id = analyze()
        # Two workers each receive the message and die before settling anything.
        for _ in range(2):
            assert queue.receive(10)
            queue.redeliver_all()

        runner.drain()  # the third receive exceeds the policy: SQS moves it to the DLQ
        queue.duplicate_dead_letters()
        runner.drain_dead_letters()

        assert _read(client, source_video_id, analysis_id)["state"] == "failed"
        assert len(_refunds(clean_database, account_id)) == 1
        assert _balance(client) == GRANT


class TestALateResultCannotReviveASettledFailure:
    def test_candidates_found_after_the_dlq_settled_the_analysis_are_discarded(
        self, analyze, runner, client, clean_database, segmentation, queue
    ):
        account_id, source_video_id, analysis_id = analyze()
        segment = segmentation.segment
        settled: list[bool] = []

        def segment_while_the_dlq_settles_it(**kwargs):
            # The handler is still live when another observer declares the Job dead.
            if not settled:
                [body] = queue.bodies("analysis")
                queue.dead_letter(QueueMessage(receipt="elsewhere", body=body), "worker lost")
                runner.drain_dead_letters()
                settled.append(True)
            return segment(**kwargs)

        segmentation.segment = segment_while_the_dlq_settles_it

        runner.drain()

        read = _read(client, source_video_id, analysis_id)
        assert read["state"] == "failed"
        assert read["candidates"] == []
        assert len(_refunds(clean_database, account_id)) == 1
        assert _balance(client) == GRANT


class TestAPoisonDeadLetterIsDroppedNotStuck:
    def test_a_dead_letter_without_a_usable_job_id_is_acked_and_the_rest_still_settle(
        self, analyze, runner, client, clean_database, queue
    ):
        account_id, source_video_id, analysis_id = analyze()
        queue.max_receive_count = 0
        runner.drain()  # past the redrive policy at once: SQS moves it to the DLQ
        queue.dead_letter(QueueMessage(receipt="poison-1", body={}), "no job id")
        queue.dead_letter(QueueMessage(receipt="poison-2", body={"job_id": "nope"}), "bad id")
        queue.dead_letter_messages.reverse()  # the poison arrives first

        runner.drain_dead_letters()

        assert queue.dead_letter_messages == []
        assert _read(client, source_video_id, analysis_id)["state"] == "failed"
        assert len(_refunds(clean_database, account_id)) == 1


class TestReconfirmingIsARetryOnlyOfARefundedFailure:
    def test_a_failed_job_whose_analysis_did_not_fail_is_a_free_duplicate(
        self, analyze, drain, client, clean_database, clock
    ):
        _account_id, source_video_id, analysis_id = analyze()
        drain()  # succeeds
        with clean_database.connection() as conn:
            conn.execute(
                "UPDATE job SET status = 'failed' WHERE reference_id = %s", (UUID(analysis_id),)
            )
        clock.advance(1)

        again = _confirm(client, source_video_id)

        assert again.status_code == 201
        assert again.json()["analysis_id"] == analysis_id
        assert again.json()["credits_charged"] == 0
        assert _balance(client) == GRANT - PRICE

    def test_it_is_refused_like_the_retry_once_the_cta_is_withdrawn(
        self, analyze, drain, client, segmentation, clock, config
    ):
        _finds_nothing(segmentation)
        _account_id, source_video_id, first_id = analyze()
        drain()
        clock.advance(1)
        _retry(client, source_video_id, first_id)
        drain()
        clock.advance(1)

        refused = _confirm(client, source_video_id)

        assert refused.status_code == 409
        assert refused.json()["detail"] == config.public["copy"]["analysis"]["retry_withdrawn"]
        assert _balance(client) == GRANT
