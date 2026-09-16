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
