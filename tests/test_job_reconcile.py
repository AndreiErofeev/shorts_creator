"""KAN-120 / KAN-114: a Job committed `queued` whose queue message never reached the wire
(process died between commit and enqueue) is found by the reconciliation sweep and run.
"""

from vidrezo.jobs.runner import JobRunner


def _import_request(**overrides):
    request = {
        "kind": "import",
        "platform": "youtube",
        "url": "https://youtube.com/watch?v=abc123",
        "rights_attested": True,
    }
    request.update(overrides)
    return request


def _upload_request():
    return {
        "kind": "upload",
        "filename": "clip.mp4",
        "declared_bytes": 1000,
        "rights_attested": True,
    }


def _after_threshold(config) -> float:
    return config.setting("jobs", "reconcile_after_seconds") + 1


def _stage(client, source_video_id: str) -> str:
    return client.get(f"/source-videos/{source_video_id}").json()["stage"]


class TestALostImportMessageIsRecovered:
    def test_an_import_whose_message_was_lost_reaches_a_terminal_stage(
        self, client, sign_in_as, queue, clock, config, drain, reconcile, source_fetch
    ):
        sign_in_as("creator@example.com")
        source_video_id = client.post("/source-videos", json=_import_request()).json()["id"]
        queue.messages.clear()  # the enqueue that never happened
        assert drain() == 0

        clock.advance(_after_threshold(config))
        assert reconcile() == 1
        drain()

        assert len(source_fetch.calls) == 1
        assert _stage(client, source_video_id) == "ready"

    def test_an_upload_whose_complete_message_was_lost_reaches_a_terminal_stage(
        self, client, sign_in_as, queue, clock, config, drain, reconcile, blob_store, media
    ):
        sign_in_as("creator@example.com")
        created = client.post("/source-videos", json=_upload_request()).json()
        blob_store.mark_parts_uploaded(created["upload"]["upload_id"], [1])
        media.probed_duration_seconds = 60
        client.post(f"/source-videos/{created['id']}/complete")
        queue.messages.clear()

        clock.advance(_after_threshold(config))
        reconcile()
        drain()

        assert _stage(client, created["id"]) == "ready"


class TestTheSweepLeavesLiveJobsAlone:
    def test_a_job_younger_than_the_threshold_is_not_re_enqueued(
        self, client, sign_in_as, queue, clock, config, reconcile
    ):
        sign_in_as("creator@example.com")
        client.post("/source-videos", json=_import_request())
        clock.advance(config.setting("jobs", "reconcile_after_seconds") - 1)

        assert reconcile() == 0
        assert len(queue.bodies(kind="import")) == 1

    def test_a_re_enqueued_job_that_also_gets_its_original_message_runs_once(
        self,
        client,
        sign_in_as,
        queue,
        clock,
        config,
        drain,
        reconcile,
        source_fetch,
        clean_database,
    ):
        sign_in_as("creator@example.com")
        source_video_id = client.post("/source-videos", json=_import_request()).json()["id"]
        # The original message is merely slow, not lost.
        clock.advance(_after_threshold(config))
        reconcile()
        assert len(queue.bodies(kind="import")) == 2

        drain()

        assert len(source_fetch.calls) == 1
        assert _stage(client, source_video_id) == "ready"
        with clean_database.connection() as conn:
            attempts = conn.execute(
                "SELECT count(*) FROM import_attempt WHERE source_video_id = %s",
                (source_video_id,),
            ).fetchone()[0]
        assert attempts == 1

    def test_a_finished_job_is_never_resurrected(
        self, client, sign_in_as, clock, config, drain, reconcile, queue
    ):
        sign_in_as("creator@example.com")
        client.post("/source-videos", json=_import_request())
        drain()

        clock.advance(_after_threshold(config))

        assert reconcile() == 0
        assert queue.bodies(kind="import") == []

    def test_a_running_job_is_not_re_enqueued(
        self, client, sign_in_as, clock, config, clean_database, ports
    ):
        sign_in_as("creator@example.com")
        client.post("/source-videos", json=_import_request())
        sweeper = JobRunner(pool=clean_database, ports=ports, config=config)
        seen_mid_run = []

        def slow_import(context):
            clock.advance(_after_threshold(config))
            seen_mid_run.append(sweeper.reconcile())

        JobRunner(
            pool=clean_database, ports=ports, config=config, handlers={"import": slow_import}
        ).drain()

        assert seen_mid_run == [0]

    def test_a_job_just_re_enqueued_waits_another_threshold_before_the_next(
        self, client, sign_in_as, queue, clock, config, reconcile
    ):
        sign_in_as("creator@example.com")
        client.post("/source-videos", json=_import_request())
        queue.messages.clear()
        clock.advance(_after_threshold(config))
        assert reconcile() == 1

        assert reconcile() == 0
        clock.advance(_after_threshold(config))
        assert reconcile() == 1


class TestUnreplayableJobsAreSkipped:
    def test_a_lost_mail_job_is_not_re_enqueued(
        self, client, make_account, queue, clock, config, reconcile
    ):
        """The sign-in token rides only the message (never persisted), so a replay has
        nothing to send; the user requests another link."""
        make_account("creator@example.com")
        client.post("/auth/magic-link", json={"email": "creator@example.com"})
        queue.messages.clear()
        clock.advance(_after_threshold(config))

        assert reconcile() == 0
        assert queue.bodies(kind="mail") == []
