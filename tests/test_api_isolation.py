"""ADR 0002: the API's world is RDS, the S3 gateway endpoint and one SQS endpoint.

Anything it sends over the open internet has to move into a worker instead.
"""

import socket

import pytest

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
