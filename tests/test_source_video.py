import io
import sys
import types
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

import psycopg
import pytest

from vidrezo.ports.source_fetch import FetchResult, YtDlpSourceFetch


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


class TestImportAttemptCap:
    """KAN-112: each failed import Job lets /complete mint the next attempt (KAN-89), so
    without a ceiling a client could buy unbounded worker effort on one Source Video."""

    @pytest.fixture(autouse=True)
    def _small_cap(self, config):
        config.server["source_video"]["max_import_attempts"] = 2

    def _incomplete_upload(self, client, blob_store):
        part_size = 8 * 1024 * 1024
        created = client.post(
            "/source-videos", json=_upload_request(declared_bytes=part_size * 2 + 1000)
        ).json()
        blob_store.mark_parts_uploaded(created["upload"]["upload_id"], [1, 2])
        return created

    def test_n_failed_attempts_are_accepted_and_the_next_is_refused_for_good(
        self, client, sign_in_as, blob_store, drain, config
    ):
        sign_in_as("creator@example.com")
        max_attempts = config.setting("source_video", "max_import_attempts")
        exhausted = config.public["copy"]["source_video"]["import_attempts_exhausted"]
        created = self._incomplete_upload(client, blob_store)
        source_video_id = created["id"]

        for _ in range(max_attempts):
            assert client.post(f"/source-videos/{source_video_id}/complete").status_code == 202
            assert drain() == 1

        refused = client.post(f"/source-videos/{source_video_id}/complete")
        assert refused.status_code == 409
        assert refused.json() == {"detail": exhausted}
        assert drain() == 0  # no new attempt was queued

        read = client.get(f"/source-videos/{source_video_id}").json()
        assert read["stage"] == "receive_failed"
        assert read["message"] == exhausted

        # Terminal: even a now-complete upload does not revive it.
        blob_store.mark_parts_uploaded(created["upload"]["upload_id"], [3])
        assert client.post(f"/source-videos/{source_video_id}/complete").status_code == 409
        assert drain() == 0

    def test_a_retry_on_the_last_allowed_attempt_still_reaches_ready(
        self, client, sign_in_as, blob_store, drain, media, config
    ):
        sign_in_as("creator@example.com")
        max_attempts = config.setting("source_video", "max_import_attempts")
        created = self._incomplete_upload(client, blob_store)
        source_video_id = created["id"]

        for _ in range(max_attempts - 1):
            assert client.post(f"/source-videos/{source_video_id}/complete").status_code == 202
            drain()
        failed = client.get(f"/source-videos/{source_video_id}").json()
        assert failed["stage"] == "receive_failed"
        assert failed["message"] is None  # not yet exhausted: a retry is still on offer

        blob_store.mark_parts_uploaded(created["upload"]["upload_id"], [3])
        assert client.post(f"/source-videos/{source_video_id}/complete").status_code == 202
        drain()

        assert client.get(f"/source-videos/{source_video_id}").json()["stage"] == "ready"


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
    the chosen plan, not because the query text pins a tiebreaker — a code review confirmed the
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


def _install_fake_yt_dlp(monkeypatch, produce_info, *, captured_options=None):
    """Stands in for the real `import yt_dlp` inside YtDlpSourceFetch.fetch. `produce_info`
    is handed the temp directory yt-dlp would have downloaded into (derived from the
    `outtmpl` option) and must write whatever file(s) it wants there and return the info
    dict `extract_info` would have returned. `captured_options`, if given, gets the
    options dict `YoutubeDL(...)` was constructed with appended to it — the seam repair
    cycle 1, blocker A uses to inspect what fetch() actually told yt-dlp, as opposed to
    what FakeSourceFetch merely records was passed into `fetch()` itself.
    """

    class _FakeYoutubeDL:
        def __init__(self, options):
            self._options = options
            if captured_options is not None:
                captured_options.append(options)

        def __enter__(self):
            return self

        def __exit__(self, *exc_info):
            return False

        def extract_info(self, url, download=True):
            return produce_info(Path(self._options["outtmpl"]).parent)

    class DownloadError(Exception):
        pass

    fake_module = types.ModuleType("yt_dlp")
    fake_module.YoutubeDL = _FakeYoutubeDL
    fake_module.utils = types.SimpleNamespace(DownloadError=DownloadError)
    monkeypatch.setitem(sys.modules, "yt_dlp", fake_module)
    return fake_module


@dataclass
class _ChunkRecordingBlobStore:
    """Not FakeBlobStore: this one exists to make a real claim about *how* `put` is
    called, not just to record what ends up stored. `put` here reads `source` a bounded
    chunk at a time, the way S3BlobStore.put's upload_fileobj does — a plain `bytes`
    object (what the pre-KAN-116 code handed `put`) has no `.read()` at all, so this
    fake's `put` raises AttributeError against the old code rather than merely failing an
    assertion. That is what makes the test below prove a shape change, not a tautology.
    """

    chunk_size: int
    put_calls: list = field(default_factory=list)
    read_sizes: list = field(default_factory=list)
    received: bytes = b""

    def put(self, key, source):
        self.put_calls.append(key)
        chunks = []
        while chunk := source.read(self.chunk_size):
            self.read_sizes.append(len(chunk))
            chunks.append(chunk)
        self.received = b"".join(chunks)


class TestYtDlpSourceFetchStreaming:
    def test_fetch_streams_the_downloaded_file_without_materializing_it_in_memory(
        self, monkeypatch
    ):
        """KAN-116: YtDlpSourceFetch.fetch used to do Path(...).read_bytes() (the whole
        downloaded file into one `bytes`) and hand that to blob_store.put — a 5 GB
        allocation per concurrent import at the Source Video ceiling. This proves the
        replacement hands `put` a file object it can read incrementally instead, and that
        bytes_fetched (which drives both the 5 GB backstop and the delete-on-oversize
        cleanup) is still correct — sourced from the file's size on disk, not from a
        buffer that no longer exists. A ~10 KB fixture file is enough to prove the shape;
        no test here needs to allocate anything close to 5 GB.
        """
        content = (bytes(range(256)) * 40)[:10_000]
        chunk_size = 1024

        def produce_info(tmp_dir: Path) -> dict:
            filepath = tmp_dir / "source.mp4"
            filepath.write_bytes(content)
            return {"duration": 42.0, "requested_downloads": [{"filepath": str(filepath)}]}

        _install_fake_yt_dlp(monkeypatch, produce_info)
        blob_store = _ChunkRecordingBlobStore(chunk_size=chunk_size)
        fetch = YtDlpSourceFetch(blob_store=blob_store)

        result = fetch.fetch(
            url="https://youtube.com/watch?v=abc123",
            blob_key="source-videos/x/import",
            max_height_px=1080,
            max_bytes=5_368_709_120,
        )

        assert blob_store.put_calls == ["source-videos/x/import"]
        assert blob_store.received == content
        # Consumed across more than one bounded read, not handed over whole in one call.
        assert len(blob_store.read_sizes) > 1
        assert all(size <= chunk_size for size in blob_store.read_sizes)
        # bytes_fetched must still be right, sourced independently of the stream reads.
        assert result.bytes_fetched == len(content)
        assert result.duration_seconds == 42.0

    def test_fetch_never_performs_an_unbounded_read_against_the_downloaded_file(
        self, monkeypatch
    ):
        """The test above proves `put` is handed something with `.read()` that
        `_ChunkRecordingBlobStore` happens to call in bounded chunks — it does NOT prove
        the file was never fully materialized before that. `io.BytesIO(filepath.read_bytes())`
        would still satisfy every assertion above (BytesIO.read(n) is also bounded) while
        reinstating the exact bug KAN-116 closes: the whole file resident in memory at
        once, just wrapped in a stream-shaped object afterwards.

        This spies one level lower, on the actual file I/O `Path.open`/`Path.read_bytes`
        perform, regardless of what `fetch` does with the result afterwards.
        `Path.read_bytes()` is implemented (cpython pathlib) as `with self.open('rb') as
        f: return f.read()` — a bare `f.read()` requests the whole remaining file in one
        call (default `size=-1`). A streaming implementation that hands the open file
        object straight to `blob_store.put` never calls `.read()` itself at all; only the
        blob store's bounded loop does, with an explicit positive size each time. So: any
        read with `size` missing/negative, on the actual downloaded file, means the whole
        file was pulled into one buffer somewhere in `fetch` before `put` ever saw it.
        """
        content = (bytes(range(256)) * 200)[:50_000]
        chunk_size = 4096
        read_sizes: list = []
        real_open = Path.open
        target: dict = {}

        class _ReadSizeSpy:
            def __init__(self, real):
                self._real = real

            def __enter__(self):
                self._real.__enter__()
                return self

            def __exit__(self, *exc_info):
                return self._real.__exit__(*exc_info)

            def read(self, size=-1):
                read_sizes.append(size)
                return self._real.read(size)

            def __getattr__(self, name):
                return getattr(self._real, name)

        def spy_open(self, *args, **kwargs):
            real_file = real_open(self, *args, **kwargs)
            if target.get("path") is not None and self == target["path"]:
                return _ReadSizeSpy(real_file)
            return real_file

        def produce_info(tmp_dir: Path) -> dict:
            filepath = tmp_dir / "source.mp4"
            filepath.write_bytes(content)
            # Arm the spy only once the real path is known — Path.open is monkeypatched
            # for the whole process during this test, so it must stay a no-op passthrough
            # for every path except the one file under test.
            target["path"] = filepath
            return {"duration": 1.0, "requested_downloads": [{"filepath": str(filepath)}]}

        monkeypatch.setattr(Path, "open", spy_open)
        _install_fake_yt_dlp(monkeypatch, produce_info)
        blob_store = _ChunkRecordingBlobStore(chunk_size=chunk_size)
        fetch = YtDlpSourceFetch(blob_store=blob_store)

        result = fetch.fetch(
            url="https://youtube.com/watch?v=abc123",
            blob_key="source-videos/x/import",
            max_height_px=1080,
            max_bytes=5_368_709_120,
        )

        assert result.bytes_fetched == len(content)
        assert blob_store.received == content
        # The real proof: every read against the downloaded file requested a bounded,
        # positive size. A missing/negative size (read-everything) never happened.
        assert read_sizes, "the spy never saw a read — target path wiring is broken"
        assert all(isinstance(size, int) and size > 0 for size in read_sizes)
        assert all(size <= chunk_size for size in read_sizes)
        assert len(read_sizes) > 1

    def test_bytes_fetched_reflects_the_named_download_not_a_directory_mate(
        self, monkeypatch
    ):
        """bytes_fetched now comes from `Path(filepath).stat().st_size` instead of
        `len(data)`. Nothing before this pinned *which* file that stat targets — a stray
        `.part` file, a sidecar, or "the biggest file in the temp dir" would all look
        identical to the happy-path test above, whose temp dir only ever holds one file.
        This plants a second, differently-sized file next to the real download and
        proves bytes_fetched (and the stored payload) track the exact path
        `requested_downloads[0]["filepath"]` names, not anything else sitting beside it.
        """
        content = b"a" * 3_333
        decoy_content = b"b" * 77_777  # much larger, must not be what gets measured/stored

        def produce_info(tmp_dir: Path) -> dict:
            (tmp_dir / "source.mp4.part").write_bytes(decoy_content)
            filepath = tmp_dir / "source.mp4"
            filepath.write_bytes(content)
            return {"duration": 5.0, "requested_downloads": [{"filepath": str(filepath)}]}

        _install_fake_yt_dlp(monkeypatch, produce_info)
        blob_store = _ChunkRecordingBlobStore(chunk_size=1024)
        fetch = YtDlpSourceFetch(blob_store=blob_store)

        result = fetch.fetch(
            url="https://youtube.com/watch?v=abc123",
            blob_key="source-videos/x/import",
            max_height_px=1080,
            max_bytes=5_368_709_120,
        )

        assert result.bytes_fetched == len(content)
        assert result.bytes_fetched != len(decoy_content)
        assert blob_store.received == content

    def test_fetch_passes_the_given_max_bytes_to_yt_dlp_as_max_filesize(self, monkeypatch):
        """Repair cycle 1, blocker A: mutation testing proved deleting `"max_filesize":
        max_bytes` from the yt-dlp options dict left all 173 tests green.
        `test_the_fetch_is_called_with_the_configured_byte_ceiling` (below) only proves
        fetch_and_probe passes max_bytes into `source_fetch.fetch(...)` at the
        FakeSourceFetch boundary — it never inspects what YtDlpSourceFetch does with the
        argument once inside. This uses `_install_fake_yt_dlp`'s `captured_options` seam
        to inspect the actual options dict handed to `yt_dlp.YoutubeDL`.
        """

        def produce_info(tmp_dir: Path) -> dict:
            filepath = tmp_dir / "source.mp4"
            filepath.write_bytes(b"x" * 100)
            return {"duration": 1.0, "requested_downloads": [{"filepath": str(filepath)}]}

        captured_options: list[dict] = []
        _install_fake_yt_dlp(monkeypatch, produce_info, captured_options=captured_options)
        fetch = YtDlpSourceFetch(blob_store=_ChunkRecordingBlobStore(chunk_size=1024))

        fetch.fetch(
            url="https://youtube.com/watch?v=abc123",
            blob_key="source-videos/x/import",
            max_height_px=1080,
            max_bytes=123_456_789,
        )

        assert len(captured_options) == 1
        assert captured_options[0]["max_filesize"] == 123_456_789

    def test_fetch_refuses_more_than_one_downloaded_component(self, monkeypatch):
        """`downloaded[0]` (fetch, ~line 114) takes the first entry of
        `requested_downloads` with no check there is exactly one. It is provably one
        today for this fetcher's single format+range selector, but a future
        multi-format selector or `download_ranges` would silently stat only the first
        component: undercounting bytes_fetched (which drives the 5 GB backstop) and
        leaving the other downloaded file(s) un-uploaded with no error. This forces two
        entries into `requested_downloads` and proves the fetch fails loudly instead."""

        def produce_info(tmp_dir: Path) -> dict:
            video = tmp_dir / "source.f137.mp4"
            video.write_bytes(b"v" * 10)
            audio = tmp_dir / "source.f140.m4a"
            audio.write_bytes(b"a" * 20)
            return {
                "duration": 1.0,
                "requested_downloads": [{"filepath": str(video)}, {"filepath": str(audio)}],
            }

        _install_fake_yt_dlp(monkeypatch, produce_info)
        fetch = YtDlpSourceFetch(blob_store=_ChunkRecordingBlobStore(chunk_size=1024))

        with pytest.raises(RuntimeError, match="2"):
            fetch.fetch(
                url="https://youtube.com/watch?v=abc123",
                blob_key="source-videos/x/import",
                max_height_px=1080,
                max_bytes=5_368_709_120,
            )


class TestFakeBlobStoreRoundTrip:
    """`FakeBlobStore.put` used to just take `bytes` and store it verbatim
    (`self.objects[key] = data`); KAN-116 widened it to read `source` in bounded 64 KiB
    chunks and reassemble (tests/fakes.py), mirroring how `S3BlobStore.put`'s
    `upload_fileobj` would consume it. No existing test asserts on stored content at
    all (only membership: `blob_key in/not in blob_store.objects`) — a truncating,
    reordering, or off-by-one reassembly bug in the fake would pass the whole suite
    while silently diverging from what the real adapter stores. This proves the fake's
    `put`-then-`get` round trip is byte-identical for a payload spanning several chunk
    boundaries, including a partial final chunk.
    """

    def test_put_then_get_is_byte_identical_across_several_chunk_boundaries(
        self, blob_store
    ):
        chunk = 64 * 1024
        payload = bytes((i * 7 + 3) % 256 for i in range(chunk * 3 + 777))

        blob_store.put("source-videos/roundtrip/import", io.BytesIO(payload))

        stored = blob_store.get("source-videos/roundtrip/import")
        assert stored == payload
        assert len(stored) == len(payload)

    def test_put_consumes_its_source_in_bounded_chunks_not_one_whole_read(self, blob_store):
        """Repair cycle 1, blocker B: collapsing `FakeBlobStore.put`'s chunked loop to a
        single `source.read()` leaves the round-trip test above green too — byte-identity
        after put-then-get is invariant to how many reads it took to get there.
        `FakeBlobStore` is what every other drain-path test in the suite runs against, so
        a fake that quietly stops being a faithful (streaming) double weakens the whole
        safety net. This wraps the source in a spy that records the `size` argument of
        every `read` call and proves there is more than one, and that none of them asked
        for the whole remaining payload at once.
        """

        class _ReadSizeRecordingSource:
            def __init__(self, data: bytes):
                self._buffer = io.BytesIO(data)
                self.read_sizes: list[int] = []

            def read(self, size=-1):
                self.read_sizes.append(size)
                return self._buffer.read(size)

        payload = bytes((i * 3 + 1) % 256 for i in range(64 * 1024 * 3 + 500))
        source = _ReadSizeRecordingSource(payload)

        blob_store.put("source-videos/chunked/import", source)

        assert blob_store.get("source-videos/chunked/import") == payload
        assert len(source.read_sizes) > 1
        # A whole-file read is requested with size=-1 (or no argument at all, same
        # default) — every call here must instead have asked for a bounded, positive size.
        assert all(size is not None and size > 0 for size in source.read_sizes)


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


def _arrange_completed_import(conn, *, account_id, ports, bytes_fetched, platform="youtube"):
    """Store-level arrangement only (matches conftest's insert_token/grant_credits shape):
    a source_video + a completed import_attempt with an exact bytes_fetched, and — unlike
    creating it through the API — no accompanying `job` row, so it contributes nothing to
    import_capacity_used_bytes's pending-reservation half. Used by the cap boundary tests
    below to pin `used_bytes` to an exact value with nothing else in play."""
    from uuid import uuid4

    from vidrezo.api import store as api_store

    source_video_id = uuid4()
    api_store.insert_source_video(
        conn,
        source_video_id=source_video_id,
        account_id=account_id,
        kind="import",
        blob_key=f"source-videos/{source_video_id}/import",
        platform=platform,
        source_url="https://youtube.com/watch?v=arranged",
        now=ports.clock.now(),
    )
    api_store.insert_import_attempt(
        conn,
        source_video_id=source_video_id,
        account_id=account_id,
        platform=platform,
        client="visionos",
        outcome="succeeded",
        bytes_fetched=bytes_fetched,
        now=ports.clock.now(),
    )


class _ShortLockTimeoutPool:
    """Test-only proxy matching the one `.connection()` method `_create_import` calls on
    its `pool` argument. Sets a short `lock_timeout` on the checked-out connection before
    handing it over, so a genuine block on another session's still-open advisory lock
    (test_concurrent_imports_do_not_race_past_the_cap below deliberately holds one open)
    raises psycopg.errors.LockNotAvailable within milliseconds instead of hanging the
    test forever — this repo's `clean_database` pool is shared and has no such timeout by
    default. Resets it before the connection goes back to that shared pool, so the
    setting cannot leak onto whatever test reuses this physical connection next.
    """

    def __init__(self, pool):
        self._pool = pool

    @contextmanager
    def connection(self):
        with self._pool.connection() as conn:
            # autocommit=True first: `_create_import` sets autocommit=False itself as
            # its own first statement, which psycopg refuses mid-transaction — the SET
            # below must run and fully commit before handing the connection over.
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


class TestImportMonthlyCap:
    """AC6, repair cycle 1 blocker 2. R3 proved two distinct failures against the cycle-1
    check: (a) no reservation — several imports created back-to-back, none drained yet,
    all read the same unchanged completed-usage total and all passed; (b) a genuine race
    — two concurrent creates both read the same stale total under a forced Barrier. The
    fix threads a worst-case reservation (per-item cap) for every not-yet-terminal import
    Job into the same advisory-locked check the credit ledger already proved this shape
    for (api/routes/source_video.py:_create_import, api/store.py:import_capacity_used_bytes).
    """

    def test_an_account_under_the_cap_may_still_import(self, client, sign_in_as):
        sign_in_as("creator@example.com")

        response = client.post("/source-videos", json=_import_request())

        assert response.status_code == 201
        assert response.json()["stage"] == "received"

    def test_one_byte_under_the_cap_is_still_allowed(
        self, client, sign_in_as, clean_database, ports, config
    ):
        account_id = sign_in_as("creator@example.com")
        cap_bytes = config.setting("import", "monthly_cap_bytes")
        with clean_database.connection() as conn:
            _arrange_completed_import(
                conn, account_id=account_id, ports=ports, bytes_fetched=cap_bytes - 1
            )

        response = client.post("/source-videos", json=_import_request())

        assert response.status_code == 201

    def test_exactly_at_the_cap_is_refused(
        self, client, sign_in_as, clean_database, ports, config
    ):
        account_id = sign_in_as("creator@example.com")
        cap_bytes = config.setting("import", "monthly_cap_bytes")
        with clean_database.connection() as conn:
            _arrange_completed_import(
                conn, account_id=account_id, ports=ports, bytes_fetched=cap_bytes
            )

        response = client.post("/source-videos", json=_import_request())

        assert response.status_code == 422
        assert response.json()["detail"] == config.public["copy"]["import"]["monthly_cap_exceeded"]

    def test_one_byte_over_the_cap_is_refused(
        self, client, sign_in_as, clean_database, ports, config
    ):
        account_id = sign_in_as("creator@example.com")
        cap_bytes = config.setting("import", "monthly_cap_bytes")
        with clean_database.connection() as conn:
            _arrange_completed_import(
                conn, account_id=account_id, ports=ports, bytes_fetched=cap_bytes + 1
            )

        response = client.post("/source-videos", json=_import_request())

        assert response.status_code == 422

    def test_repeated_sequential_imports_are_refused_once_reservations_reach_the_cap(
        self, client, sign_in_as, config
    ):
        """R3's first proof, reproduced and closed: 5 ordinary sequential imports (no
        concurrency, nothing drained) reached 26.8 GB against a 10 GB cap under the old
        completed-usage-only check. Each import Job now counts as a worst-case
        (max_item_bytes) reservation against the cap from the moment it is *created*, so
        a burst of creates is bounded without any of them needing to finish first."""
        sign_in_as("creator@example.com")
        cap_bytes = config.setting("import", "monthly_cap_bytes")
        max_item_bytes = config.setting("source_video", "max_bytes")
        max_possible = cap_bytes // max_item_bytes

        statuses = [
            client.post("/source-videos", json=_import_request()).status_code
            for _ in range(max_possible + 2)
        ]

        assert statuses.count(201) == max_possible
        assert statuses[max_possible:] == [422] * (len(statuses) - max_possible)

    def test_concurrent_imports_do_not_race_past_the_cap(
        self, sign_in_as, clean_database, ports, config
    ):
        """R3's second proof, reproduced and closed, then found undependable on a
        confirmation pass: the previous version of this test raced 20 real threads via
        `ThreadPoolExecutor(...).map()` and its docstring claimed a "forced Barrier" that
        was never actually in the code. Measured directly: with the advisory lock removed
        from `_create_import`, that version passed 6/6 running in isolation (a cold pool
        — tests/conftest.py's `min_size=1` — serialises the racers by accident, hiding
        the race) and failed 8/8 running in the full suite (pool already warm to
        `max_size=4` from earlier tests, so real overlap happens). A guard whose result
        depends on how warm an unrelated fixture's connection pool happens to be is not
        a guard.

        This version copies test_credit_ledger.py's
        test_the_trigger_alone_does_not_stop_a_true_concurrent_race shape instead: two
        connections, the inner one committing (or in this case, the real call under test
        raising) while the outer one is still open — deterministic because nothing here
        depends on OS thread scheduling, pool warmth, `max_size`, or machine speed.

        "outer" plays a real first `_create_import` caller that has already taken the
        very advisory lock that function takes (same `hashtextextended(account_id, 1)`
        formula) and inserted a full cap's worth of pending reservations — but has not
        committed. That is deliberately indistinguishable, to anyone else, from a second
        real in-flight `_create_import` call. "inner" is the *actual* `create_source_video`
        route function — the real code under test, unmodified — given a connection with a
        short `lock_timeout` (via `_ShortLockTimeoutPool` above) purely so that a genuine
        block on outer's still-open lock raises `LockNotAvailable` in ~200ms instead of
        deadlocking the test (in production there is no timeout: inner would simply wait
        for outer to commit, then correctly see it was refused).

        If `_create_import` still takes the lock before reading capacity: inner blocks on
        outer's hold and raises `LockNotAvailable` — proof the two reservations are being
        serialised, which is what this test asserts. Delete the lock line and inner never
        attempts it, walks straight past outer's uncommitted reservations under READ
        COMMITTED exactly as credit_ledger's proof describes, and returns 201 instead of
        raising — the assertion fails, red.
        """
        from uuid import uuid4

        from vidrezo.api import store as api_store
        from vidrezo.api.routes.source_video import CreateSourceVideoRequest, create_source_video
        from vidrezo.domain.jobs import JobKind

        account_id = sign_in_as("creator@example.com")
        cap_bytes = config.setting("import", "monthly_cap_bytes")
        max_item_bytes = config.setting("source_video", "max_bytes")
        max_possible = cap_bytes // max_item_bytes
        request = CreateSourceVideoRequest(**_import_request())
        now = ports.clock.now()

        with clean_database.connection() as conn_outer:  # opened, never committed below
            # Kept deliberately after KAN-115 centralised the pool's autocommit reset,
            # and NOT because the pool still leaks -- it does not. This test's whole
            # design thesis, spelled out in the docstring above, is that its result
            # cannot depend on "OS thread scheduling, pool warmth, max_size, or machine
            # speed"; the previous version of it was thrown away for failing exactly
            # that. Without this line the test still passes, but only because sibling
            # tests earlier in this class happen to run `_create_import` first and
            # launder the shared pool's connections on the way past -- measured: with
            # the central reset disabled it passes in the full suite and fails when run
            # alone. A test that needs a specific predecessor to be correct is the thing
            # this one was rewritten to stop being, so it pins its own precondition.
            conn_outer.autocommit = False
            conn_outer.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 1))", (str(account_id),)
            )
            for _ in range(max_possible):  # a full cap's worth of pending reservations
                source_video_id = uuid4()
                key = f"source-videos/{source_video_id}/import"
                api_store.insert_source_video(
                    conn_outer,
                    source_video_id=source_video_id,
                    account_id=account_id,
                    kind="import",
                    blob_key=key,
                    platform="youtube",
                    source_url="https://youtube.com/watch?v=arranged",
                    now=now,
                )
                api_store.insert_job(
                    conn_outer,
                    kind=JobKind.IMPORT,
                    payload={"source_video_id": str(source_video_id), "blob_key": key},
                    reference_type="source_video",
                    reference_id=source_video_id,
                    idempotency_key=str(source_video_id),
                    now=now,
                )

            with pytest.raises(psycopg.errors.LockNotAvailable):
                create_source_video(
                    request,
                    pool=_ShortLockTimeoutPool(clean_database),
                    ports=ports,
                    config=config,
                    account=(account_id, "creator@example.com"),
                )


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

    def test_a_successful_import_on_a_non_default_platform_records_that_platform(
        self, client, sign_in_as, drain, source_fetch, clean_database
    ):
        """R2 (repair cycle 1, blocker 3): every prior success-path test used the
        default platform (youtube) — mutating handlers.py's `platform=row.platform` to a
        hardcoded "youtube" on the success path still passed the whole 108-test suite,
        because the only non-default-platform test scripted a refusal, not a success.
        This drives a real success on `vk` and pins the recorded row to it specifically,
        which that mutation would flip."""
        from vidrezo.api import store as api_store

        sign_in_as("creator@example.com")
        vk_url = "https://vk.com/video-1_1"
        source_fetch.results[vk_url] = FetchResult(
            duration_seconds=30.0, bytes_fetched=555_000, client="vk-client"
        )

        created = client.post(
            "/source-videos", json=_import_request(platform="vk", url=vk_url)
        ).json()
        drain()

        assert client.get(f"/source-videos/{created['id']}").json()["stage"] == "ready"
        with clean_database.connection() as conn:
            vk_attempts = api_store.import_attempts_for_platform(conn, platform="vk")
            youtube_attempts = api_store.import_attempts_for_platform(conn, platform="youtube")
        assert len(vk_attempts) == 1
        assert vk_attempts[0].outcome == "succeeded"
        assert vk_attempts[0].client == "vk-client"
        assert youtube_attempts == []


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


class TestImportUrlSafety:
    """Repair cycle 1, blocker 1 (SSRF). R3 proved `platform="youtube"` paired with a
    literal cloud metadata IP was accepted and stored verbatim, and the importer's
    direct, unproxied egress (ADR 0002/KAN-37) would shell straight out to it. One test
    per rejection class, plus R3's exact repro string, plus a positive control."""

    def test_rejects_a_non_https_scheme(self, client, sign_in_as, config):
        sign_in_as("creator@example.com")

        response = client.post(
            "/source-videos", json=_import_request(url="http://youtube.com/watch?v=abc123")
        )

        assert response.status_code == 422
        assert response.json()["detail"] == config.public["copy"]["import"]["invalid_url"]

    def test_rejects_a_host_that_does_not_match_the_declared_platform(
        self, client, sign_in_as, config
    ):
        sign_in_as("creator@example.com")

        response = client.post(
            "/source-videos",
            json=_import_request(platform="youtube", url="https://evil.example.com/watch"),
        )

        assert response.status_code == 422
        assert response.json()["detail"] == config.public["copy"]["import"]["invalid_url"]

    def test_rejects_a_literal_cloud_metadata_ip_as_the_host(self, client, sign_in_as, config):
        sign_in_as("creator@example.com")

        response = client.post(
            "/source-videos",
            json=_import_request(platform="youtube", url="https://169.254.169.254/"),
        )

        assert response.status_code == 422
        assert response.json()["detail"] == config.public["copy"]["import"]["invalid_url"]

    def test_rejects_the_exact_r3_metadata_endpoint_repro_string(
        self, client, sign_in_as, config
    ):
        """Verbatim regression test for R3's repro."""
        sign_in_as("creator@example.com")

        response = client.post(
            "/source-videos",
            json=_import_request(
                platform="youtube",
                url="http://169.254.169.254/latest/meta-data/iam/security-credentials/",
            ),
        )

        assert response.status_code == 422
        assert response.json()["detail"] == config.public["copy"]["import"]["invalid_url"]

    def test_rejects_a_literal_private_ip_as_the_host(self, client, sign_in_as, config):
        sign_in_as("creator@example.com")

        response = client.post(
            "/source-videos",
            json=_import_request(platform="youtube", url="https://10.0.0.5/watch"),
        )

        assert response.status_code == 422
        assert response.json()["detail"] == config.public["copy"]["import"]["invalid_url"]

    def test_rejects_an_allowed_hostname_that_resolves_inward(
        self, client, sign_in_as, config, monkeypatch
    ):
        """A hostname can pass the platform-host allowlist and still resolve to an
        internal address (DNS rebinding, a stale/misconfigured allowlist entry, ...) —
        belt and braces beyond the string-only checks above."""
        sign_in_as("creator@example.com")
        monkeypatch.setattr(
            "vidrezo.api.routes.source_video._resolve_addresses",
            lambda host: ["169.254.169.254"],
        )

        response = client.post("/source-videos", json=_import_request())

        assert response.status_code == 422
        assert response.json()["detail"] == config.public["copy"]["import"]["invalid_url"]

    def test_accepts_a_valid_https_url_for_its_declared_platform(self, client, sign_in_as):
        sign_in_as("creator@example.com")

        response = client.post("/source-videos", json=_import_request())

        assert response.status_code == 201


class TestImportSizeAndDurationCaps:
    """Repair cycle 1: blocker 2's per-item ceiling and should-fix 5's duration cap.
    Both are only knowable after the fetch (an import has no declared_bytes the way an
    upload does), so — decision, stated: reject after measuring, not abort mid-fetch.
    Aborting mid-download needs the real yt-dlp adapter to track progress and kill the
    subprocess partway through, which is real vendor-specific mechanics this suite could
    not verify either way (only FakeSourceFetch runs in tests) — reject-after-measuring
    is the same shape the upload path already uses (probe completes, then the limit is
    checked), keeps engine/source_video.py's two probe functions symmetric, and records
    an accurate bytes_fetched/duration_seconds for the audit trail regardless of outcome.
    """

    def test_a_fetch_over_the_5gb_backstop_reaches_receive_failed_naming_the_limit(
        self, client, sign_in_as, drain, source_fetch, config
    ):
        sign_in_as("creator@example.com")
        max_bytes = config.setting("source_video", "max_bytes")
        url = _import_request()["url"]
        source_fetch.results[url] = FetchResult(
            duration_seconds=60.0, bytes_fetched=max_bytes + 1, client="visionos"
        )

        created = client.post("/source-videos", json=_import_request()).json()
        drain()

        read = client.get(f"/source-videos/{created['id']}").json()
        assert read["stage"] == "receive_failed"
        assert "5 GB" in read["message"]

    def test_a_fetch_exactly_at_the_5gb_backstop_reaches_ready(
        self, client, sign_in_as, drain, source_fetch, config
    ):
        sign_in_as("creator@example.com")
        max_bytes = config.setting("source_video", "max_bytes")
        url = _import_request()["url"]
        source_fetch.results[url] = FetchResult(
            duration_seconds=60.0, bytes_fetched=max_bytes, client="visionos"
        )

        created = client.post("/source-videos", json=_import_request()).json()
        drain()

        assert client.get(f"/source-videos/{created['id']}").json()["stage"] == "ready"

    def test_an_oversized_fetch_is_still_recorded_as_succeeded_not_a_platform_refusal(
        self, client, sign_in_as, drain, source_fetch, config, clean_database
    ):
        """The fetch itself worked — the Source Video is refused on policy grounds, not
        because the platform blocked anything. Recording this as "refused" would pollute
        AC7's per-platform bot-wall signal (KAN-78's 25% trip-wire) with a self-inflicted
        policy rejection that has nothing to do with platform reliability."""
        from vidrezo.api import store as api_store

        sign_in_as("creator@example.com")
        max_bytes = config.setting("source_video", "max_bytes")
        url = _import_request()["url"]
        source_fetch.results[url] = FetchResult(
            duration_seconds=60.0, bytes_fetched=max_bytes + 1, client="visionos"
        )

        client.post("/source-videos", json=_import_request())
        drain()

        with clean_database.connection() as conn:
            attempts = api_store.import_attempts_for_platform(conn, platform="youtube")
        assert attempts[0].outcome == "succeeded"
        assert attempts[0].bytes_fetched == max_bytes + 1

    def test_a_15_hour_fetch_reaches_receive_failed_naming_the_limit(
        self, client, sign_in_as, drain, source_fetch, config
    ):
        """R3: a 15-hour fetch was marked ready with no failure reason under the
        cycle-1 code — imports inherited no duration cap at all."""
        sign_in_as("creator@example.com")
        url = _import_request()["url"]
        source_fetch.results[url] = FetchResult(
            duration_seconds=15 * 3600, bytes_fetched=1_000_000, client="visionos"
        )

        created = client.post("/source-videos", json=_import_request()).json()
        drain()

        read = client.get(f"/source-videos/{created['id']}").json()
        assert read["stage"] == "receive_failed"
        assert "3 hour" in read["message"]

    def test_a_fetch_exactly_at_the_duration_limit_reaches_ready(
        self, client, sign_in_as, drain, source_fetch, config
    ):
        sign_in_as("creator@example.com")
        max_seconds = config.setting("source_video", "max_duration_seconds")
        url = _import_request()["url"]
        source_fetch.results[url] = FetchResult(
            duration_seconds=float(max_seconds), bytes_fetched=1_000_000, client="visionos"
        )

        created = client.post("/source-videos", json=_import_request()).json()
        drain()

        assert client.get(f"/source-videos/{created['id']}").json()["stage"] == "ready"

    def test_the_fetch_is_called_with_the_configured_byte_ceiling(
        self, client, sign_in_as, drain, source_fetch, config
    ):
        """Repair cycle 2: the port now gets a byte ceiling up front (YtDlpSourceFetch
        passes it to yt-dlp as max_filesize) instead of only being policed after the
        whole file already landed. If the `max_bytes=max_bytes` argument were ever
        dropped from fetch_and_probe's call, this is what would catch it — the backstop
        tests above (over/exactly-at the 5 GB limit) exercise the post-fetch check and
        would keep passing either way, since FakeSourceFetch never enforces the ceiling
        itself, only records it.
        """
        sign_in_as("creator@example.com")

        client.post("/source-videos", json=_import_request())
        drain()

        assert len(source_fetch.calls) == 1
        assert source_fetch.calls[0]["max_bytes"] == config.setting("source_video", "max_bytes")

    def test_an_oversized_fetch_deletes_the_already_stored_blob(
        self, client, sign_in_as, drain, source_fetch, blob_store, config
    ):
        """Repair cycle 2: fetch_and_probe rejects an oversized result only after the
        object is already `put` into the blob store (FakeSourceFetch mirrors
        YtDlpSourceFetch's real write-before-return here) — nothing removed it before
        this fix, a permanent storage leak on every oversized import."""
        sign_in_as("creator@example.com")
        max_bytes = config.setting("source_video", "max_bytes")
        url = _import_request()["url"]
        source_fetch.results[url] = FetchResult(
            duration_seconds=60.0, bytes_fetched=max_bytes + 1, client="visionos"
        )

        created = client.post("/source-videos", json=_import_request()).json()
        blob_key = f"source-videos/{created['id']}/import"
        drain()

        assert client.get(f"/source-videos/{created['id']}").json()["stage"] == "receive_failed"
        assert blob_key not in blob_store.objects


class TestImportAttemptAppendOnly:
    """Repair cycle 1, blocker 4: D3 called import_attempt append-only, but nothing
    enforced it — a plain UPDATE/DELETE succeeded. Both AC6 (the monthly cap) and
    KAN-78's 25% trip-wire read this table as ground truth; it must be un-rewritable,
    the identical guarantee credit_entry already carries (see TestAppendOnly,
    tests/test_credit_ledger.py)."""

    def test_updating_an_import_attempt_row_is_rejected_by_the_database(
        self, client, sign_in_as, drain, clean_database
    ):
        from vidrezo.api import store as api_store

        sign_in_as("creator@example.com")
        client.post("/source-videos", json=_import_request())
        drain()
        with clean_database.connection() as conn:
            attempt_id = api_store.import_attempts_for_platform(conn, platform="youtube")[0].id

        with pytest.raises(Exception, match="append-only"):
            with clean_database.connection() as conn:
                conn.execute(
                    "UPDATE import_attempt SET bytes_fetched = 0 WHERE id = %s", (attempt_id,)
                )

    def test_deleting_an_import_attempt_row_is_rejected_by_the_database(
        self, client, sign_in_as, drain, clean_database
    ):
        from vidrezo.api import store as api_store

        sign_in_as("creator@example.com")
        client.post("/source-videos", json=_import_request())
        drain()
        with clean_database.connection() as conn:
            attempt_id = api_store.import_attempts_for_platform(conn, platform="youtube")[0].id

        with pytest.raises(Exception, match="append-only"):
            with clean_database.connection() as conn:
                conn.execute("DELETE FROM import_attempt WHERE id = %s", (attempt_id,))
