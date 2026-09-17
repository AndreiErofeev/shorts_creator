import pytest

from vidrezo.ports.source_fetch import FetchResult


def _upload_request(**overrides):
    request = {
        "kind": "upload",
        "filename": "clip.mp4",
        "declared_bytes": 1000,
        "rights_attested": True,
    }
    request.update(overrides)
    return request


def _import_request(**overrides):
    request = {
        "kind": "import",
        "platform": "youtube",
        "url": "https://youtube.com/watch?v=abc123",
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

    def test_a_failing_abort_does_not_mask_the_original_insert_error(
        self, client, sign_in_as, blob_store, monkeypatch
    ):
        """R3 (KAN-89 repair 2): the cleanup abort in create_source_video's except block used
        to be a bare call followed by `raise` — if the abort itself raised (real S3
        NoSuchUpload/ClientError/network), that bare `raise` was never reached and the
        original DB error was only reachable via `__context__`. The abort must be
        best-effort so the original exception is always what actually propagates.
        """
        sign_in_as("creator@example.com")

        def broken_insert(*args, **kwargs):
            raise RuntimeError("db insert failed")

        def broken_abort(*args, **kwargs):
            raise RuntimeError("NoSuchUpload: abort failed too")

        monkeypatch.setattr(
            "vidrezo.api.routes.source_video.store.insert_source_video", broken_insert
        )
        monkeypatch.setattr(blob_store, "abort_multipart_upload", broken_abort)

        with pytest.raises(RuntimeError, match="db insert failed"):
            client.post("/source-videos", json=_upload_request())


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
        """R2 (KAN-89 repair 2): FakeBlobStore.list_parts now raises NoSuchUpload once an
        upload has been finalized, the way real S3's ListParts does — it used to return the
        dict complete_multipart_upload last wrote, which hid that resume_upload had no
        try/except around list_parts and would 500 against real S3. The route now catches
        NoSuchUpload and returns the same graceful "nothing left to upload" answer, so this
        200 proves actual parity with S3, not just survival against a lenient fake.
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
        assert resumed.json() == {
            "completed_parts": [],
            "upload": {
                "key": created["upload"]["key"],
                "upload_id": created["upload"]["upload_id"],
                "parts": [],
            },
        }

    def test_resume_after_the_upload_was_aborted_does_not_error(
        self, client, sign_in_as, blob_store
    ):
        """The same NoSuchUpload path, reached via abort instead of completion — S3 raises
        it from ListParts after AbortMultipartUpload too, not just after a successful
        finalize."""
        sign_in_as("creator@example.com")
        created = client.post("/source-videos", json=_upload_request()).json()
        source_video_id = created["id"]
        blob_store.abort_multipart_upload(created["upload"]["key"], created["upload"]["upload_id"])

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


class TestFailedImportCanBeRetried:
    """R1 (KAN-89 repair 2): insert_job used to always insert at attempt=1, so
    `UNIQUE (kind, idempotency_key, attempt)` bound a Source Video to exactly one Job row
    for its whole lifetime — including after that Job reached terminal `failed`. A client
    that did exactly what AC3 promises (upload the missing part, call /complete again) got
    202 back, but insert_job's ON CONFLICT DO NOTHING just handed back the same failed row;
    the route re-enqueued it, and claim()'s `WHERE status = 'queued'` refused it, so the
    retry was silently dropped and the video stayed `receive_failed` forever. This drives
    the full sequence — fail, resume, complete again, drain — and checks it actually reaches
    `ready`.
    """

    def test_a_failed_import_can_be_retried_after_the_missing_part_lands(
        self, client, sign_in_as, blob_store, drain, queue, media
    ):
        sign_in_as("creator@example.com")
        part_size = 8 * 1024 * 1024
        created = client.post(
            "/source-videos", json=_upload_request(declared_bytes=part_size * 2 + 1000)
        ).json()
        source_video_id = created["id"]
        upload_id = created["upload"]["upload_id"]

        # Only 2 of the 3 required parts land, so the import Job fails.
        blob_store.mark_parts_uploaded(upload_id, [1, 2])
        first_complete = client.post(f"/source-videos/{source_video_id}/complete")
        assert first_complete.status_code == 202
        drain()

        failed = client.get(f"/source-videos/{source_video_id}").json()
        assert failed["stage"] == "receive_failed"
        assert queue.dead_lettered != []

        # The client does exactly what AC3 promises: resume, land the missing part, complete.
        resumed = client.get(f"/source-videos/{source_video_id}/upload").json()
        assert [p["part_number"] for p in resumed["upload"]["parts"]] == [3]
        blob_store.mark_parts_uploaded(upload_id, [3])

        second_complete = client.post(f"/source-videos/{source_video_id}/complete")
        assert second_complete.status_code == 202

        handled = drain()
        assert handled == 1  # the retry's new attempt was actually claimed and run

        ready = client.get(f"/source-videos/{source_video_id}").json()
        assert ready["stage"] == "ready"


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

    R4 (KAN-89 repair 2): as originally written this test could not fail. `job_reference_idx`
    is `(reference_type, reference_id, queued_at DESC, seq DESC)` from migrations/0005, which
    ships in this same branch — so in every real test run Postgres serves this query via an
    Index Scan on that index, and an Index Scan walks rows in the index's own order (seq DESC
    among ties) *regardless of what the query's ORDER BY clause actually lists*. That means
    even the unfixed `"ORDER BY queued_at DESC"` (no seq) came back correct by accident of
    the chosen plan, not because the query text pins a tiebreaker — a reviewer confirmed the
    old query returns the wrong (older) row 20/20 trials once the planner is forced off that
    index. `SET LOCAL enable_indexscan/enable_bitmapscan = off` below forces the same
    Seq Scan + explicit Sort a cost-based planner is always free to choose (a bigger table, a
    different Postgres version, a stale ANALYZE), so the assertion is now driven by the query
    text alone. `SET LOCAL` is scoped to this transaction, so nothing leaks onto the shared
    session-scoped pool for other tests. `latest_job_for` is called directly (not through
    `client.get`, which would run on its own transaction/connection and drop the forced
    plan) so the forced-plan assertion is airtight; the original end-to-end stage assertion
    is kept alongside it, unforced, as it stood before.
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

            # Force Seq Scan + Sort so the tie is broken by the query text's own ORDER BY,
            # not by whichever order an Index Scan happens to walk job_reference_idx in.
            conn.execute("SET LOCAL enable_indexscan = off")
            conn.execute("SET LOCAL enable_bitmapscan = off")
            latest = api_store.latest_job_for(
                conn, reference_type="source_video", reference_id=source_video_id
            )
            # An undefined tie could read back "succeeded" (the older Job). seq
            # (migrations/0005) makes the later, failed insert win instead, every time.
            assert latest.status == "failed"

        read = client.get(f"/source-videos/{source_video_id}").json()
        assert read["stage"] == "receive_failed"


# --- Import (KAN-91) -------------------------------------------------------------------


class TestImportCreation:
    def test_rejects_creation_without_a_truthy_rights_attestation(self, client, sign_in_as):
        sign_in_as("creator@example.com")

        response = client.post("/source-videos", json=_import_request(rights_attested=False))

        assert response.status_code == 422

    def test_returns_received_and_enqueues_exactly_one_import_job(self, client, sign_in_as, queue):
        """AC1's rights-attestation rule is the same Pydantic validator either kind takes
        (see the test above) — this proves the rest of the import-creation contract: no
        presigned multipart parts (there is nothing to PUT straight to S3 for a URL), and
        the fetch is queued immediately rather than waiting on a separate /complete call."""
        sign_in_as("creator@example.com")

        response = client.post("/source-videos", json=_import_request())

        assert response.status_code == 201
        body = response.json()
        assert body["stage"] == "received"
        assert "upload" not in body
        assert len(queue.bodies(kind="import")) == 1

    def test_rejects_an_unsupported_platform_naming_the_configured_message(
        self, client, sign_in_as, config
    ):
        sign_in_as("creator@example.com")

        response = client.post("/source-videos", json=_import_request(platform="tiktok"))

        assert response.status_code == 422
        assert (
            response.json()["detail"] == config.public["copy"]["import"]["unsupported_platform"]
        )

    def test_rejects_import_fields_mixed_into_an_upload_request(self, client, sign_in_as):
        sign_in_as("creator@example.com")

        response = client.post(
            "/source-videos", json=_upload_request(platform="youtube", url="https://x/1")
        )

        assert response.status_code == 422

    def test_rejects_upload_fields_mixed_into_an_import_request(self, client, sign_in_as):
        sign_in_as("creator@example.com")

        response = client.post("/source-videos", json=_import_request(filename="clip.mp4"))

        assert response.status_code == 422


class TestImportFetch:
    def test_a_successful_fetch_reaches_ready_and_records_the_attempt(
        self, client, sign_in_as, drain, source_fetch, clean_database
    ):
        from vidrezo.api import store as api_store

        sign_in_as("creator@example.com")
        url = _import_request()["url"]
        source_fetch.results[url] = FetchResult(
            duration_seconds=42.0, bytes_fetched=123_456, client="visionos"
        )

        created = client.post("/source-videos", json=_import_request()).json()
        drain()

        read = client.get(f"/source-videos/{created['id']}").json()
        assert read["stage"] == "ready"
        assert read["duration_seconds"] == 42.0

        with clean_database.connection() as conn:
            attempts = api_store.import_attempts_for_platform(conn, platform="youtube")
        assert len(attempts) == 1
        assert attempts[0].client == "visionos"
        assert attempts[0].outcome == "succeeded"
        assert attempts[0].bytes_fetched == 123_456
        assert str(attempts[0].source_video_id) == created["id"]

    def test_the_fetch_is_called_with_the_configured_1080p_cap(
        self, client, sign_in_as, drain, source_fetch, config
    ):
        """AC5: real yt-dlp format selection is unexercised by this suite (only
        FakeSourceFetch is), so the proof available here is that the configured cap is
        what actually reaches the port call, same limitation FfmpegMedia/S3 already have.
        """
        sign_in_as("creator@example.com")

        client.post("/source-videos", json=_import_request())
        drain()

        assert config.setting("import", "max_height_px") == 1080
        assert len(source_fetch.calls) == 1
        assert source_fetch.calls[0]["max_height_px"] == 1080

    def test_the_old_upload_finalize_path_is_unaffected_by_the_new_branch(
        self, client, sign_in_as, blob_store, drain, media
    ):
        """D1: handle_import now branches on origin — this re-proves the upload branch
        with no new port involved, same shape as TestSourceVideoProbe, guarding against a
        regression the branch split could introduce."""
        sign_in_as("creator@example.com")
        created = client.post("/source-videos", json=_upload_request()).json()
        source_video_id = created["id"]
        blob_store.mark_parts_uploaded(created["upload"]["upload_id"], [1])
        client.post(f"/source-videos/{source_video_id}/complete")

        media.probed_duration_seconds = 99.0
        drain()

        read = client.get(f"/source-videos/{source_video_id}").json()
        assert read["stage"] == "ready"
        assert read["duration_seconds"] == 99.0


class TestImportRefusal:
    def test_a_refused_import_ends_receive_failed_with_the_upload_instead_message(
        self, client, sign_in_as, drain, source_fetch, queue, config, clean_database
    ):
        """AC4: D4's soft-success design — the Job must SUCCEED (nothing dead-lettered),
        with the configured "upload instead" copy as the message, not a bare
        receive_failed/None the way TestImportHandlerFailure's genuine crash produces."""
        from vidrezo.api import store as api_store

        sign_in_as("creator@example.com")
        url = _import_request()["url"]
        source_fetch.refusals[url] = "visionos"

        created = client.post("/source-videos", json=_import_request()).json()
        drain()

        assert queue.dead_lettered == []
        read = client.get(f"/source-videos/{created['id']}").json()
        assert read["stage"] == "receive_failed"
        assert read["message"] == config.public["copy"]["import"]["refused"]
        assert read["duration_seconds"] is None

        with clean_database.connection() as conn:
            attempts = api_store.import_attempts_for_platform(conn, platform="youtube")
        assert len(attempts) == 1
        assert attempts[0].outcome == "refused"
        assert attempts[0].client == "visionos"
        assert attempts[0].bytes_fetched == 0


class TestImportNeverChargesCredits:
    """AC3: no path — success or refusal — may write a Credit Ledger entry."""

    def test_a_successful_import_writes_no_credit_ledger_entry(
        self, client, sign_in_as, drain, clean_database
    ):
        from vidrezo.api import store as api_store

        account_id = sign_in_as("creator@example.com")

        client.post("/source-videos", json=_import_request())
        drain()

        with clean_database.connection() as conn:
            assert api_store.balance_for_account(conn, account_id=account_id) == 0
            assert api_store.entries_for_account(conn, account_id=account_id) == []

    def test_a_refused_import_writes_no_credit_ledger_entry(
        self, client, sign_in_as, drain, source_fetch, clean_database
    ):
        from vidrezo.api import store as api_store

        account_id = sign_in_as("creator@example.com")
        url = _import_request()["url"]
        source_fetch.refusals[url] = "visionos"

        client.post("/source-videos", json=_import_request())
        drain()

        with clean_database.connection() as conn:
            assert api_store.balance_for_account(conn, account_id=account_id) == 0
            assert api_store.entries_for_account(conn, account_id=account_id) == []


class TestImportMonthlyCap:
    def test_an_account_under_the_cap_may_still_import(self, client, sign_in_as):
        sign_in_as("creator@example.com")

        response = client.post("/source-videos", json=_import_request())

        assert response.status_code == 201
        assert response.json()["stage"] == "received"

    def test_an_account_at_or_over_the_cap_is_refused_with_the_configured_message(
        self, client, sign_in_as, clean_database, ports, config
    ):
        from uuid import UUID

        from vidrezo.api import store as api_store

        account_id = sign_in_as("creator@example.com")
        first = client.post("/source-videos", json=_import_request()).json()
        cap_bytes = config.setting("import", "monthly_cap_bytes")

        with clean_database.connection() as conn:
            api_store.insert_import_attempt(
                conn,
                source_video_id=UUID(first["id"]),
                account_id=account_id,
                platform="youtube",
                client="visionos",
                outcome="succeeded",
                bytes_fetched=cap_bytes,
                now=ports.clock.now(),
            )

        response = client.post("/source-videos", json=_import_request())

        assert response.status_code == 422
        assert response.json()["detail"] == config.public["copy"]["import"]["monthly_cap_exceeded"]


class TestImportAttemptQueryablePerPlatform:
    """AC7: platform, client and outcome, queryable per platform — not just written."""

    def test_attempts_on_different_platforms_are_isolated_by_platform_query(
        self, client, sign_in_as, drain, source_fetch, clean_database
    ):
        from vidrezo.api import store as api_store

        sign_in_as("creator@example.com")
        vk_url = "https://vk.com/video-1_1"
        source_fetch.refusals[vk_url] = "some-client"

        client.post("/source-videos", json=_import_request())  # youtube, succeeds
        client.post("/source-videos", json=_import_request(platform="vk", url=vk_url))
        drain()

        with clean_database.connection() as conn:
            youtube_attempts = api_store.import_attempts_for_platform(conn, platform="youtube")
            vk_attempts = api_store.import_attempts_for_platform(conn, platform="vk")

        assert len(youtube_attempts) == 1
        assert youtube_attempts[0].outcome == "succeeded"
        assert len(vk_attempts) == 1
        assert vk_attempts[0].outcome == "refused"
        assert vk_attempts[0].client == "some-client"


class TestImportRouteGuards:
    """An import-origin row has no upload_id/multipart upload to resume or complete —
    these routes must refuse it cleanly rather than crash on a None upload_id."""

    def test_resume_upload_404s_for_an_import_kind_source_video(self, client, sign_in_as):
        sign_in_as("creator@example.com")
        created = client.post("/source-videos", json=_import_request()).json()

        response = client.get(f"/source-videos/{created['id']}/upload")

        assert response.status_code == 404

    def test_complete_404s_for_an_import_kind_source_video(self, client, sign_in_as):
        sign_in_as("creator@example.com")
        created = client.post("/source-videos", json=_import_request()).json()

        response = client.post(f"/source-videos/{created['id']}/complete")

        assert response.status_code == 404


class TestImportProxyConfig:
    def test_the_proxy_endpoint_is_declared_and_unset(self, config):
        """AC8: present as config, empty — no code path reads it (grepped by hand; see
        the implementation report), so there is nothing to wire a test against."""
        assert config.setting("import", "proxy_url") == ""
