class TestConfigContract:
    def test_serves_the_stage_names_the_frontend_renders(self, client):
        stages = client.get("/config").json()["stages"]

        assert stages["ready"] == "Ready to review"
        assert set(stages) >= {"receiving", "ready", "expired"}

    def test_serves_the_sign_in_copy_including_the_delivery_wait(self, client):
        sign_in = client.get("/config").json()["copy"]["sign_in"]

        assert sign_in["submit"] == "Email me a sign-in link"
        assert "90 seconds" in sign_in["sent_notice"]

    def test_serves_the_account_copy_the_account_screen_renders(self, client):
        account = client.get("/config").json()["copy"]["account"]

        assert account["balance_label"] == "Credit balance"
        assert "{days}" in account["source_video_retention_label"]
        assert "{days}" in account["clip_retention_label"]

    def test_never_serves_server_side_tunables(self, client):
        body = client.get("/config").json()

        assert "magic_link" not in body
        assert "jobs" not in body
        assert "credit_ledger" not in body

    def test_serves_the_part_size_a_browser_needs_to_slice_an_upload_but_not_the_limits(
        self, client
    ):
        body = client.get("/config").json()

        assert body["source_video"]["part_size_bytes"] == 8388608
        assert "max_bytes" not in body["source_video"]
        assert "max_duration_seconds" not in body["source_video"]
