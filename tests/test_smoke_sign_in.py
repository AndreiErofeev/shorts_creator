class TestSignInSmoke:
    def test_a_creator_asks_for_a_link_and_ends_up_signed_in(
        self, client, mailer, drain, make_account
    ):
        make_account("creator@example.com")

        requested = client.post("/auth/magic-link", json={"email": "creator@example.com"})
        assert requested.status_code == 202

        drain()

        link = mailer.only().body.split("?token=")[1].split()[0]
        assert client.post("/auth/session", json={"token": link}).status_code == 200
        assert client.get("/auth/me").json()["email"] == "creator@example.com"
