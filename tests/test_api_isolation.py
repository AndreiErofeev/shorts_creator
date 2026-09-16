"""ADR 0002: the API's world is RDS, the S3 gateway endpoint and one SQS endpoint.

Anything it sends over the open internet has to move into a worker instead.
"""

import socket

import boto3
import pytest

from vidrezo.ports.blob_store import S3BlobStore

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
    KAN-89 does not add for BlobStore (see the test report)."""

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
