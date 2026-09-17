import pytest


def _upload_request(**overrides):
    request = {
        "kind": "upload",
        "filename": "clip.mp4",
        "declared_bytes": 1000,
        "rights_attested": True,
    }
    request.update(overrides)
    return request


class TestSourceVideoCreation:
    def test_rejects_creation_without_signing_in(self, client):
        response = client.post("/source-videos", json=_upload_request())

        assert response.status_code == 401

    def test_rejects_creation_without_a_truthy_rights_attestation(self, client, sign_in_as):
        sign_in_as("creator@example.com")

        response = client.post("/source-videos", json=_upload_request(rights_attested=False))

        assert response.status_code == 422

    def test_returns_presigned_multipart_parts_and_never_accepts_bytes(self, client, sign_in_as):
        sign_in_as("creator@example.com")

        response = client.post("/source-videos", json=_upload_request())

        assert response.status_code == 201
        body = response.json()
        assert body["stage"] == "receiving"
        parts = body["upload"]["parts"]
        assert parts == [{"part_number": 1, "url": parts[0]["url"]}]
        assert "uploadId=" in parts[0]["url"]
        # Nothing in the route signature accepts a request body containing file bytes —
        # the browser's PUTs to those presigned URLs never touch this API.


class TestUploadResume:
    def test_resumes_from_completed_parts_and_completes_successfully(
        self, client, sign_in_as, blob_store, drain, media
    ):
        sign_in_as("creator@example.com")
        part_size = 8 * 1024 * 1024
        created = client.post(
            "/source-videos", json=_upload_request(declared_bytes=part_size * 2 + 1000)
        ).json()
        source_video_id = created["id"]
        upload_id = created["upload"]["upload_id"]
        assert [p["part_number"] for p in created["upload"]["parts"]] == [1, 2, 3]

        # The connection drops after parts 1 and 2 land directly with S3.
        blob_store.mark_parts_uploaded(upload_id, [1, 2])

        resumed = client.get(f"/source-videos/{source_video_id}/upload").json()
        assert resumed["completed_parts"] == [1, 2]
        assert [p["part_number"] for p in resumed["upload"]["parts"]] == [3]

        # The browser finishes the last part and tells the API it is done.
        blob_store.mark_parts_uploaded(upload_id, [3])
        completed = client.post(f"/source-videos/{source_video_id}/complete")
        assert completed.status_code == 202

        media.probed_duration_seconds = 120.0
        drain()

        assert client.get(f"/source-videos/{source_video_id}").json()["stage"] == "ready"


class TestSourceVideoLimits:
    def test_rejects_a_source_over_5gb_naming_the_limit(self, client, sign_in_as, config):
        sign_in_as("creator@example.com")
        max_bytes = config.setting("source_video", "max_bytes")

        response = client.post(
            "/source-videos",
            json=_upload_request(filename="huge.mp4", declared_bytes=max_bytes + 1),
        )

        assert response.status_code == 422
        assert "5 GB" in response.json()["detail"]

    def test_a_source_over_3_hours_reaches_receive_failed_naming_the_limit(
        self, client, sign_in_as, blob_store, drain, media
    ):
        sign_in_as("creator@example.com")
        created = client.post("/source-videos", json=_upload_request(filename="long.mp4")).json()
        source_video_id = created["id"]
        blob_store.mark_parts_uploaded(created["upload"]["upload_id"], [1])
        client.post(f"/source-videos/{source_video_id}/complete")

        media.probed_duration_seconds = 10_801.0  # one second over the 3-hour limit
        drain()

        read = client.get(f"/source-videos/{source_video_id}").json()
        assert read["stage"] == "receive_failed"
        assert "3 hour" in read["message"]


class TestSourceVideoProbe:
    def test_a_probe_job_records_duration_and_the_source_video_reaches_ready(
        self, client, sign_in_as, blob_store, drain, media
    ):
        sign_in_as("creator@example.com")
        created = client.post("/source-videos", json=_upload_request()).json()
        source_video_id = created["id"]
        blob_store.mark_parts_uploaded(created["upload"]["upload_id"], [1])
        client.post(f"/source-videos/{source_video_id}/complete")

        media.probed_duration_seconds = 42.0
        drain()

        read = client.get(f"/source-videos/{source_video_id}").json()
        assert read["stage"] == "ready"
        assert read["duration_seconds"] == 42.0


class TestSourceVideoStage:
    def test_stage_is_derived_from_the_latest_job_and_rendered_from_config(
        self, client, sign_in_as, blob_store, drain, media, config
    ):
        sign_in_as("creator@example.com")
        created = client.post("/source-videos", json=_upload_request()).json()
        source_video_id = created["id"]

        # No Job yet — still uploading.
        receiving = client.get(f"/source-videos/{source_video_id}").json()
        assert receiving["stage"] == "receiving"
        assert receiving["stage_label"] == config.public["stages"]["receiving"]

        # The upload is done and the import Job is queued but hasn't run.
        blob_store.mark_parts_uploaded(created["upload"]["upload_id"], [1])
        client.post(f"/source-videos/{source_video_id}/complete")
        received = client.get(f"/source-videos/{source_video_id}").json()
        assert received["stage"] == "received"
        assert received["stage_label"] == config.public["stages"]["received"]

        media.probed_duration_seconds = 10.0
        drain()

        ready = client.get(f"/source-videos/{source_video_id}").json()
        assert ready["stage"] == "ready"
        assert ready["stage_label"] == config.public["stages"]["ready"]


class TestIncompleteUpload:
    def test_completing_with_fewer_parts_than_declared_fails_the_job_not_the_video(
        self, client, sign_in_as, blob_store, drain, queue
    ):
        """A truncated S3 object must never be finalized and probed as if it were whole."""
        sign_in_as("creator@example.com")
        part_size = 8 * 1024 * 1024
        created = client.post(
            "/source-videos", json=_upload_request(declared_bytes=part_size * 2 + 1000)
        ).json()
        source_video_id = created["id"]
        upload_id = created["upload"]["upload_id"]

        # Only 2 of the 3 required parts ever landed, but the browser calls complete anyway.
        blob_store.mark_parts_uploaded(upload_id, [1, 2])
        client.post(f"/source-videos/{source_video_id}/complete")

        drain()

        key = created["upload"]["key"]
        assert key not in blob_store.objects  # never finalized into an object
        assert blob_store.multipart_uploads[upload_id] == [1, 2]  # still there, still abortable
        assert queue.dead_lettered != []
        assert client.get(f"/source-videos/{source_video_id}").json()["stage"] == "receive_failed"


class TestOrphanedUploadOnCreateFailure:
    def test_a_failed_row_insert_aborts_the_multipart_upload_it_already_started(
        self, client, sign_in_as, blob_store, monkeypatch
    ):
        """No DB row must never mean an unresumable, unabortable, unsweepable S3 upload."""
        sign_in_as("creator@example.com")

        def broken_insert(*args, **kwargs):
            raise RuntimeError("db insert failed")

        monkeypatch.setattr(
            "vidrezo.api.routes.source_video.store.insert_source_video", broken_insert
        )

        with pytest.raises(RuntimeError):
            client.post("/source-videos", json=_upload_request())

        assert len(blob_store.aborted) == 1
        assert blob_store.multipart_uploads == {}


class TestAbandonedUpload:
    def test_an_abandoned_upload_is_abortable_and_leaves_no_charge(
        self, client, sign_in_as, blob_store
    ):
        sign_in_as("creator@example.com")
        created = client.post("/source-videos", json=_upload_request()).json()
        key = created["upload"]["key"]
        upload_id = created["upload"]["upload_id"]

        blob_store.abort_multipart_upload(key, upload_id)

        assert upload_id in blob_store.aborted
        assert upload_id not in blob_store.multipart_uploads
        # The row survives so slice 21's sweep can find it via reference_id/created_at.
        assert client.get(f"/source-videos/{created['id']}").status_code == 200


class TestSourceVideoAuthorization:
    """Untested before this pass: the spec's one seam explicitly must prove "no account
    reaches another's Source Video", and nothing in the KAN-89 suite exercised it — every
    other test drives a single signed-in `client`, which cannot even construct the
    cross-account case. `second_client` (tests/conftest.py) is a second, independently
    cookied TestClient against the same app/DB/ports, added for exactly this."""

    def test_no_account_reaches_another_accounts_source_video(
        self, client, second_client, sign_in_as, make_account, sign_in_token
    ):
        sign_in_as("owner@example.com")
        created = client.post("/source-videos", json=_upload_request()).json()
        source_video_id = created["id"]

        make_account("intruder@example.com")
        token = sign_in_token("intruder@example.com")
        assert second_client.post("/auth/session", json={"token": token}).status_code == 200

        assert second_client.get(f"/source-videos/{source_video_id}").status_code == 404
        assert second_client.get(f"/source-videos/{source_video_id}/upload").status_code == 404
        assert (
            second_client.post(f"/source-videos/{source_video_id}/complete").status_code == 404
        )


class TestUploadResumeEdgeCases:
    """AC3's own test proves resume presigns only the missing tail of a contiguous run.
    These probe the shapes that trip up a naive "presign everything after the highest
    completed part number" implementation, and the boundaries either side of that one case.
    """

    def test_resume_with_zero_parts_completed_presigns_every_part(
        self, client, sign_in_as, config
    ):
        sign_in_as("creator@example.com")
        part_size = config.public["source_video"]["part_size_bytes"]
        created = client.post(
            "/source-videos", json=_upload_request(declared_bytes=part_size * 2 + 1000)
        ).json()

        resumed = client.get(f"/source-videos/{created['id']}/upload").json()

        assert resumed["completed_parts"] == []
        assert [p["part_number"] for p in resumed["upload"]["parts"]] == [1, 2, 3]

    def test_resume_with_every_part_already_completed_presigns_nothing(
        self, client, sign_in_as, blob_store, config
    ):
        sign_in_as("creator@example.com")
        part_size = config.public["source_video"]["part_size_bytes"]
        created = client.post(
            "/source-videos", json=_upload_request(declared_bytes=part_size * 2 + 1000)
        ).json()
        upload_id = created["upload"]["upload_id"]
        blob_store.mark_parts_uploaded(upload_id, [1, 2, 3])

        resumed = client.get(f"/source-videos/{created['id']}/upload").json()

        assert resumed["completed_parts"] == [1, 2, 3]
        assert resumed["upload"]["parts"] == []

    def test_resume_with_a_gap_in_completed_parts_asks_only_for_the_missing_one(
        self, client, sign_in_as, blob_store, config
    ):
        """Parts land in whatever order the browser's concurrent PUTs finish in — mark 3
        before 1 to prove the gap is found by set membership, not by "> the highest so
        far"."""
        sign_in_as("creator@example.com")
        part_size = config.public["source_video"]["part_size_bytes"]
        created = client.post(
            "/source-videos", json=_upload_request(declared_bytes=part_size * 2 + 1000)
        ).json()
        upload_id = created["upload"]["upload_id"]
        blob_store.mark_parts_uploaded(upload_id, [3, 1])

        resumed = client.get(f"/source-videos/{created['id']}/upload").json()

        assert resumed["completed_parts"] == [1, 3]
        assert [p["part_number"] for p in resumed["upload"]["parts"]] == [2]

    def test_resume_after_the_upload_already_completed_does_not_error(
        self, client, sign_in_as, blob_store, drain, media
    ):
        """Documents current behaviour only. Real S3 raises NoSuchUpload from ListParts once
        an upload has been finalized with CompleteMultipartUpload; FakeBlobStore does not
        model that (list_parts just reads the dict complete_multipart_upload last wrote), so
        a 200 here proves the route survives a late resume request against the fake — it
        does NOT prove parity with real S3's post-completion behaviour. See the test report.
        """
        sign_in_as("creator@example.com")
        created = client.post("/source-videos", json=_upload_request()).json()
        source_video_id = created["id"]
        blob_store.mark_parts_uploaded(created["upload"]["upload_id"], [1])
        client.post(f"/source-videos/{source_video_id}/complete")
        drain()
        assert client.get(f"/source-videos/{source_video_id}").json()["stage"] == "ready"

        resumed = client.get(f"/source-videos/{source_video_id}/upload")

        assert resumed.status_code == 200
        assert resumed.json()["upload"]["parts"] == []


class TestSourceVideoLimitBoundaries:
    """AC4's own tests prove `max_bytes + 1` is refused and that the word "5 GB" appears
    somewhere in the message. Neither proves the message is actually sourced from config
    (a hardcoded "5 GB" string would pass that assertion too), and neither proves the limit
    itself is inclusive at the boundary rather than off by one."""

    def test_a_source_exactly_at_the_byte_limit_is_accepted(self, client, sign_in_as, config):
        sign_in_as("creator@example.com")
        max_bytes = config.setting("source_video", "max_bytes")

        response = client.post(
            "/source-videos", json=_upload_request(declared_bytes=max_bytes)
        )

        assert response.status_code == 201

    def test_the_over_byte_limit_message_is_exactly_the_configured_copy(
        self, client, sign_in_as, config
    ):
        sign_in_as("creator@example.com")
        max_bytes = config.setting("source_video", "max_bytes")

        response = client.post(
            "/source-videos", json=_upload_request(declared_bytes=max_bytes + 1)
        )

        max_gb = max_bytes / (1024**3)
        expected = config.public["copy"]["source_video"]["too_large"].format(max_gb=f"{max_gb:g}")
        assert response.json()["detail"] == expected

    def test_a_source_exactly_at_the_duration_limit_reaches_ready(
        self, client, sign_in_as, blob_store, drain, media, config
    ):
        sign_in_as("creator@example.com")
        created = client.post("/source-videos", json=_upload_request()).json()
        source_video_id = created["id"]
        blob_store.mark_parts_uploaded(created["upload"]["upload_id"], [1])
        client.post(f"/source-videos/{source_video_id}/complete")

        max_seconds = config.setting("source_video", "max_duration_seconds")
        media.probed_duration_seconds = float(max_seconds)
        drain()

        read = client.get(f"/source-videos/{source_video_id}").json()
        assert read["stage"] == "ready"

    def test_the_over_duration_limit_message_is_exactly_the_configured_copy(
        self, client, sign_in_as, blob_store, drain, media, config
    ):
        sign_in_as("creator@example.com")
        created = client.post("/source-videos", json=_upload_request()).json()
        source_video_id = created["id"]
        blob_store.mark_parts_uploaded(created["upload"]["upload_id"], [1])
        client.post(f"/source-videos/{source_video_id}/complete")

        max_seconds = config.setting("source_video", "max_duration_seconds")
        media.probed_duration_seconds = max_seconds + 1
        drain()

        max_hours = max_seconds / 3600
        expected = config.public["copy"]["source_video"]["too_long"].format(
            max_hours=f"{max_hours:g}"
        )
        read = client.get(f"/source-videos/{source_video_id}").json()
        assert read["message"] == expected


class TestStageConfigCompleteness:
    """AC6: a stage key `stage_for` can return but `[public.stages]` has no copy for would
    render blank in the UI. The API-driven tests happen to hit `receiving`, `received`,
    `ready` and `receive_failed`, which is every reachable value today — but that is an
    accident of which paths those tests walk, not something enforced. This enumerates the
    function's actual domain (every latest-Job status, with and without a failure reason,
    with and without a recorded duration) and checks it against config directly, so a new
    stage_for branch with no matching config entry fails here even before a route test
    happens to reach it."""

    def test_every_stage_stage_for_can_return_has_configured_copy(self, config):
        from vidrezo.domain.jobs import JobStatus
        from vidrezo.domain.source_video import LatestJob, stage_for

        job_statuses = [None, *list(JobStatus)]
        reachable = {
            stage_for(
                latest_job=None if status is None else LatestJob(status=status),
                duration_seconds=duration,
                receive_failed_reason=reason,
            )
            for status in job_statuses
            for duration in (None, 10.0)
            for reason in (None, "too long")
        }

        assert reachable <= set(config.public["stages"])
        # And the reverse — nothing above collapses this to a single trivial key.
        assert reachable == {"receiving", "received", "ready", "receive_failed"}


class TestImportHandlerFailure:
    def test_a_probe_crash_still_reaches_a_terminal_state_and_marks_receive_failed(
        self, client, sign_in_as, blob_store, drain, queue, media, monkeypatch
    ):
        """TestIncompleteUpload already proves this for the one exception the handler raises
        itself (UploadIncomplete). This proves the runner's terminal-transition guarantee
        holds for an arbitrary, unplanned failure inside the same handler too — e.g. ffprobe
        crashing in the real FfmpegMedia adapter — not just the one path the implementer
        anticipated."""
        sign_in_as("creator@example.com")
        created = client.post("/source-videos", json=_upload_request()).json()
        source_video_id = created["id"]
        blob_store.mark_parts_uploaded(created["upload"]["upload_id"], [1])
        client.post(f"/source-videos/{source_video_id}/complete")

        def broken_probe(key):
            raise RuntimeError("ffprobe crashed")

        monkeypatch.setattr(media, "probe", broken_probe)

        drain()

        assert queue.dead_lettered != []
        read = client.get(f"/source-videos/{source_video_id}").json()
        assert read["stage"] == "receive_failed"
        # The handler never reached record_probe_result, so this is proved by the Job's own
        # terminal status via stage_for, not by a receive_failed_reason column write.
        assert read["duration_seconds"] is None


class TestImportJobRedelivery:
    def test_a_second_delivery_of_the_same_import_job_does_not_reprobe(
        self, client, sign_in_as, blob_store, queue, drain, media
    ):
        """SQS is at-least-once: the identical Job message can be handed back a second time
        (e.g. a visibility-timeout race before the first attempt's ack lands). `claim()`'s
        `WHERE status = 'queued'` is what is supposed to make that safe. This drives that
        directly: re-enqueue the exact same job_id after it has already succeeded, change
        what the probe would now return, and confirm the second delivery is a no-op rather
        than silently re-probing and overwriting an already-correct duration."""
        sign_in_as("creator@example.com")
        created = client.post("/source-videos", json=_upload_request()).json()
        source_video_id = created["id"]
        blob_store.mark_parts_uploaded(created["upload"]["upload_id"], [1])
        client.post(f"/source-videos/{source_video_id}/complete")
        redelivered_body = dict(queue.bodies(kind="import")[0])

        media.probed_duration_seconds = 30.0
        drain()
        assert client.get(f"/source-videos/{source_video_id}").json()["duration_seconds"] == 30.0

        media.probed_duration_seconds = 999.0
        queue.enqueue(redelivered_body)
        drain()

        read = client.get(f"/source-videos/{source_video_id}").json()
        assert read["stage"] == "ready"
        assert read["duration_seconds"] == 30.0  # unchanged: claim() rejected the re-run


class TestDuplicateCompleteRequest:
    """Not an acceptance criterion by name, but a real gap the objective asked for: what
    happens if the *client* — not SQS — is the one that duplicates a completed Job, by
    calling POST .../complete twice (a slow-but-successful first response, say)?

    `complete_source_video_upload` now scopes the import Job's `idempotency_key` to the
    Source Video id, and `job`'s `UNIQUE (kind, idempotency_key, attempt)` constraint (already
    in migrations/0001) makes the second insert a no-op that hands back the first Job's id
    instead of minting a second row. So a second POST .../complete never produces two
    competing Job rows — the real-S3 NoSuchUpload failure mode this test used to force (a
    second, independent CompleteMultipartUpload call) can no longer happen, because there is
    only ever one Job, hence only ever one call to complete_multipart_upload. The monkeypatch
    stays as a tripwire: if a regression ever did create a second Job, this would catch it by
    raising, and the test would go red instead of silently passing.
    """

    def test_a_second_complete_request_is_idempotent_and_ready_stays_ready(
        self, client, sign_in_as, blob_store, queue, drain, media, clock, monkeypatch
    ):
        sign_in_as("creator@example.com")
        created = client.post("/source-videos", json=_upload_request()).json()
        source_video_id = created["id"]
        blob_store.mark_parts_uploaded(created["upload"]["upload_id"], [1])

        first = client.post(f"/source-videos/{source_video_id}/complete")
        clock.advance(1)  # a real duplicate can arrive any time later, not just same-tick
        second = client.post(f"/source-videos/{source_video_id}/complete")
        assert first.status_code == 202
        assert second.status_code == 202  # duplicate is accepted, not rejected

        real_complete = blob_store.complete_multipart_upload
        calls = {"n": 0}

        def complete_once_then_raise_like_real_s3(key, upload_id, parts):
            calls["n"] += 1
            if calls["n"] > 1:
                raise RuntimeError("NoSuchUpload: the multipart upload was already completed")
            return real_complete(key, upload_id, parts)

        monkeypatch.setattr(
            blob_store, "complete_multipart_upload", complete_once_then_raise_like_real_s3
        )
        media.probed_duration_seconds = 55.0

        drain()

        assert queue.dead_lettered == []  # no Job ever hit the NoSuchUpload path
        assert calls["n"] == 1  # only one Job, so only one real finalize call was ever made
        read = client.get(f"/source-videos/{source_video_id}").json()
        assert read["duration_seconds"] == 55.0
        assert read["stage"] == "ready"  # no regression to receive_failed


class TestLatestJobOrdering:
    """D2: `latest_job_for`'s "ORDER BY queued_at DESC" ties whenever two Jobs share a
    queued_at — a coarse wall clock, or two inserts sharing one caller-supplied `now`, as
    below. SQL's ORDER BY makes no promise about tie order beyond the columns actually
    listed (Postgres is free to return either row, and a different query plan — a parallel
    or bitmap scan, a different index, a future Postgres version — can pick differently);
    AC6's stage derivation depends on "the latest Job" being well-defined, so an unlisted
    tiebreaker leaves that derivation unspecified even though this one, single-connection,
    no-concurrency harness happens to come back "correct" today with or without the fix —
    which is exactly the failure mode: a tie's outcome not being something the code controls.

    D1's fix means the public API can now only ever produce one Job per Source Video, so a
    tie can no longer be driven through it — this arranges one directly via `store.insert_job`
    (the same "arrangement, not the thing under test" use of `store` as conftest's
    `insert_token`), then pins the derived stage to the Job inserted *second*. seq
    (migrations/0005) is what makes that pin a guarantee rather than an accident.
    """

    def test_a_queued_at_tie_is_broken_by_insertion_order_not_left_undefined(
        self, client, sign_in_as, clean_database, ports
    ):
        from uuid import UUID

        from vidrezo.api import store as api_store
        from vidrezo.domain.jobs import JobKind
        from vidrezo.jobs import store as job_store

        sign_in_as("creator@example.com")
        created = client.post("/source-videos", json=_upload_request()).json()
        source_video_id = UUID(created["id"])

        now = ports.clock.now()  # both Jobs below share this instant — a genuine tie
        with clean_database.connection() as conn:
            older_job_id = api_store.insert_job(
                conn,
                kind=JobKind.IMPORT,
                payload={},
                reference_type="source_video",
                reference_id=source_video_id,
                idempotency_key="older",
                now=now,
            )
            job_store.mark_succeeded(conn, job_id=older_job_id, now=now)
            api_store.record_probe_result(
                conn,
                source_video_id=source_video_id,
                duration_seconds=55.0,
                receive_failed_reason=None,
            )

            # Inserted after the row above, same queued_at: this is the true "latest".
            newer_job_id = api_store.insert_job(
                conn,
                kind=JobKind.IMPORT,
                payload={},
                reference_type="source_video",
                reference_id=source_video_id,
                idempotency_key="newer",
                now=now,
            )
            job_store.mark_failed(conn, job_id=newer_job_id, error="boom", now=now)

        read = client.get(f"/source-videos/{source_video_id}").json()
        # An undefined tie could read back "ready" (the older, succeeded Job). seq
        # (migrations/0005) makes the later insert win instead, every time.
        assert read["stage"] == "receive_failed"
