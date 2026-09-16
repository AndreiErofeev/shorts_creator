class TestSignIn:
    def test_a_link_signs_its_holder_in(self, client, make_account, sign_in_token):
        make_account("creator@example.com")
        token = sign_in_token("creator@example.com")

        redeemed = client.post("/auth/session", json={"token": token})

        assert redeemed.status_code == 200
        assert client.get("/auth/me").json()["email"] == "creator@example.com"

    def test_a_link_works_once(self, client, make_account, sign_in_token):
        make_account("creator@example.com")
        token = sign_in_token("creator@example.com")
        client.post("/auth/session", json={"token": token})

        reused = client.post("/auth/session", json={"token": token})

        assert reused.status_code == 401

    def test_a_link_expires(self, client, clock, config, make_account, sign_in_token):
        make_account("creator@example.com")
        token = sign_in_token("creator@example.com")

        clock.advance(config.setting("magic_link", "token_ttl_seconds") + 1)

        assert client.post("/auth/session", json={"token": token}).status_code == 401

    def test_a_token_nobody_issued_is_refused(self, client):
        assert client.post("/auth/session", json={"token": "made-up"}).status_code == 401

    def test_a_valid_token_for_an_address_with_no_account_creates_none(self, client, insert_token):
        token = insert_token("stranger@example.com")

        refused = client.post("/auth/session", json={"token": token})

        assert refused.status_code == 401
        assert client.get("/auth/me").status_code == 401


class TestSignedInIdentity:
    def test_nobody_is_signed_in_without_a_session(self, client):
        assert client.get("/auth/me").status_code == 401

    def test_a_session_expires(self, client, clock, config, make_account, sign_in_token):
        make_account("creator@example.com")
        client.post("/auth/session", json={"token": sign_in_token("creator@example.com")})

        clock.advance(config.setting("magic_link", "session_ttl_seconds") + 1)

        assert client.get("/auth/me").status_code == 401


class TestRefusedSignIn:
    def test_a_refused_link_is_still_spent(self, client, insert_token, make_account):
        """A refusal must not hand the token back: it was used, whatever the outcome."""
        token = insert_token("stranger@example.com")
        assert client.post("/auth/session", json={"token": token}).status_code == 401

        make_account("stranger@example.com")

        assert client.post("/auth/session", json={"token": token}).status_code == 401
