"""ADR 0002: the API's world is RDS, the S3 gateway endpoint and one SQS endpoint.

Anything it sends over the open internet has to move into a worker instead.
"""

import io
import socket

import boto3
import pytest

from vidrezo.ports.blob_store import NonSeekableSource, S3BlobStore

LOOPBACK = {"127.0.0.1", "::1", "localhost"}


class OutboundCallAttempted(AssertionError):
    pass


@pytest.fixture
def no_outbound_network(monkeypatch):
    real_connect = socket.socket.connect

    def guarded(self, address, *args, **kwargs):
        host = address[0] if isinstance(address, tuple) else address
        if isinstance(host, str) and host not in LOOPBACK:
            raise OutboundCallAttempted(f"the API reached out to {host}")
        return real_connect(self, address, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", guarded)


class TestApiIsolation:
    def test_no_creator_path_reaches_the_internet(
        self, client, no_outbound_network, make_account, insert_token
    ):
        make_account("creator@example.com")
        token = insert_token("creator@example.com")

        client.get("/config")
        client.post("/auth/magic-link", json={"email": "creator@example.com"})
        client.post("/auth/session", json={"token": token})
        me = client.get("/auth/me")

        assert me.status_code == 200

    def test_the_source_video_create_and_presign_path_reaches_no_socket_either(
        self, client, no_outbound_network, sign_in_as
    ):
        """AC2: presigning (create_multipart_upload, presign_part) is local SigV4 math, not
        a vendor call — this proves it under the same guard, with only ports faked."""
        sign_in_as("creator@example.com")

        created = client.post(
            "/source-videos",
            json={
                "kind": "upload",
                "filename": "clip.mp4",
                "declared_bytes": 1000,
                "rights_attested": True,
            },
        )
        assert created.status_code == 201
        source_video_id = created.json()["id"]

        assert client.get(f"/source-videos/{source_video_id}/upload").status_code == 200
        assert client.post(f"/source-videos/{source_video_id}/complete").status_code == 202
        assert client.get(f"/source-videos/{source_video_id}").status_code == 200


class TestS3BlobStorePresignIsLocal:
    """The route test above proves the ROUTE makes no socket call — trivially true, since
    every test in the suite hands it FakeBlobStore, which was never going to touch a
    socket. It does not prove the actual ADR 0002 claim, which is about the production
    adapter: that `S3BlobStore.presign_part` (SigV4 request signing) is local computation
    and not a vendor call. This proves that claim directly, against the real adapter, with
    no real AWS account: presigning never validates credentials or reaches STS or S3, so a
    client holding fabricated keys that would be rejected by any real endpoint is exactly
    the right proof that nothing here can be a network call — it would have nothing valid
    to send. `create_multipart_upload`, `complete_multipart_upload`, `list_parts` and
    `abort_multipart_upload` are genuine vendor calls and remain unverified by this suite;
    proving those needs the on-demand contract suite the spec carves out for adapters, which
    KAN-89 does not add for BlobStore (see the test report). `put` (KAN-116) has since
    gained its own narrower proof below: not that it reaches S3 correctly end to end
    (still unverified, same as the others), but that its *call shape* — the right
    method, with the caller's file object and the right bucket/key, verbatim — is what a
    stubbed client actually receives."""

    def test_presign_part_never_touches_the_network(self, no_outbound_network):
        client = boto3.client(
            "s3",
            aws_access_key_id="not-a-real-access-key",
            aws_secret_access_key="not-a-real-secret-key",
            region_name="eu-central-1",
        )
        store = S3BlobStore(client=client, bucket="vidrezo-test-bucket")

        url = store.presign_part("source-videos/x/clip.mp4", "upload-1", 3)

        assert url.startswith("https://")
        assert "PartNumber=3" in url or "partNumber=3" in url


class TestS3BlobStorePutCallShape:
    """KAN-116 changed `S3BlobStore.put` from `put_object(..., Body=data)` to
    `upload_fileobj(source, bucket, key)` (s3transfer's managed, chunked, auto-multipart
    upload — `put_object` alone is capped at S3's 5 GiB single-PUT ceiling, exactly the
    Source Video ceiling this stores). No test exercised either version of `put` against
    even a stubbed client before this — this doesn't make a network call (there is none:
    the stub never touches a socket), so it can't prove the upload actually lands in S3,
    but it does pin the one thing a silent regression back to `put_object` (or to reading
    `source` into `bytes` before handing it over) would break: the exact vendor method
    called, and that the caller's file object — not a copy, not a materialized buffer —
    is what reaches it, alongside the right bucket and key.
    """

    def test_put_streams_via_upload_fileobj_with_the_given_source_bucket_and_key(self):
        calls = []

        class _StubS3Client:
            def upload_fileobj(self, Fileobj, Bucket, Key, **kwargs):
                calls.append({"fileobj": Fileobj, "bucket": Bucket, "key": Key})

            def put_object(self, **kwargs):
                raise AssertionError(
                    "S3BlobStore.put must stream via upload_fileobj, not put_object"
                )

        store = S3BlobStore(client=_StubS3Client(), bucket="vidrezo-test-bucket")
        source = io.BytesIO(b"hello world")

        store.put("source-videos/x/import", source)

        assert len(calls) == 1
        assert calls[0]["fileobj"] is source
        assert calls[0]["bucket"] == "vidrezo-test-bucket"
        assert calls[0]["key"] == "source-videos/x/import"


class TestS3BlobStorePutSeekabilityGuard:
    """Repair cycle 1, blocker C: `put`'s docstring/comment claimed unconditionally that
    memory "stays bounded by chunk size x concurrency, not file size" — true only for a
    SEEKABLE source. Verified against the installed s3transfer (1.43.95):
    `upload_fileobj` picks `UploadSeekableInputManager` when the source is both readable
    and seekable (reads serially, hands each chunk to workers as an independent BytesIO)
    but falls back to `UploadNonSeekableInputManager` otherwise, whose
    `get_put_object_body` does `self._initial_data + fileobj.read()` — an unbounded read
    — for any body under the multipart threshold. That silently reinstates the exact
    full-materialization bug KAN-116 closes. `put` must refuse a non-seekable source
    loudly instead of silently buffering it whole; no caller needs a non-seekable source
    to work, so this only proves the refusal, not a working path for one.
    """

    def test_put_accepts_a_seekable_source(self):
        calls = []

        class _StubS3Client:
            def upload_fileobj(self, Fileobj, Bucket, Key, **kwargs):
                calls.append(Fileobj)

        store = S3BlobStore(client=_StubS3Client(), bucket="vidrezo-test-bucket")

        store.put("source-videos/x/import", io.BytesIO(b"hello world"))

        assert len(calls) == 1

    def test_put_refuses_a_non_seekable_source_instead_of_silently_buffering_it(self):
        calls = []

        class _StubS3Client:
            def upload_fileobj(self, Fileobj, Bucket, Key, **kwargs):
                calls.append(Fileobj)

        class _NonSeekableSource:
            """A minimal readable that is honest about not being seekable — the shape of
            a streamed HTTP response body or a pipe, unlike every real source this repo
            actually hands `put` today (a temp file opened with Path.open('rb'), or
            io.BytesIO in tests — both seekable)."""

            def read(self, size=-1):
                return b""

            def seekable(self):
                return False

        store = S3BlobStore(client=_StubS3Client(), bucket="vidrezo-test-bucket")

        with pytest.raises(NonSeekableSource):
            store.put("source-videos/x/import", _NonSeekableSource())

        assert calls == [], "must refuse before ever reaching upload_fileobj"


class TestS3BlobStorePutTransferConfig:
    """Repair cycle 1, blocker D: `put` called `upload_fileobj` with no `Config=`, so
    multipart_chunksize x max_concurrency — the worker's real ~80 MB memory ceiling —
    came entirely from boto3's own TransferConfig.DEFAULTS, findable nowhere in this
    repo. `S3BlobStore` now takes the three values as its own fields (defaults.toml's
    `server.blob_store`, threaded in by main.py/wiring.py) and builds a `TransferConfig`
    from them. Deliberately distinct-from-boto3's-defaults numbers here (not the real
    defaults.toml values, which are chosen to MATCH boto3's defaults and so would not
    distinguish "used my fields" from "used bare TransferConfig()") prove `put` actually
    threads its own fields through, not just that the numbers happen to agree.
    """

    def test_its_own_multipart_and_concurrency_fields_reach_upload_fileobjs_transfer_config(
        self,
    ):
        calls = []

        class _StubS3Client:
            def upload_fileobj(self, Fileobj, Bucket, Key, Config=None, **kwargs):
                calls.append(Config)

        store = S3BlobStore(
            client=_StubS3Client(),
            bucket="vidrezo-test-bucket",
            multipart_threshold_bytes=12_582_912,
            multipart_chunksize_bytes=5_242_880,
            max_concurrency=4,
        )

        store.put("source-videos/x/import", io.BytesIO(b"hello world"))

        assert len(calls) == 1
        transfer_config = calls[0]
        assert transfer_config is not None
        assert transfer_config.multipart_threshold == 12_582_912
        assert transfer_config.multipart_chunksize == 5_242_880
        assert transfer_config.max_concurrency == 4
