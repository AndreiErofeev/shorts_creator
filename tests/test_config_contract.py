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

    def test_serves_the_invite_copy_including_the_one_plain_unusable_message(self, client):
        invite = client.get("/config").json()["copy"]["invite"]

        assert invite["submit"] == "Redeem invite"
        assert invite["unusable"]
        assert invite["check_email"]  # KAN-90 repair cycle 3: the 202 pending-redemption state

    def test_never_serves_server_side_tunables(self, client):
        body = client.get("/config").json()

        assert "magic_link" not in body
        assert "jobs" not in body
        assert "credit_ledger" not in body
        assert "import" not in body

    def test_serves_a_may_fail_notice_for_every_supported_import_platform(self, client, config):
        """AC2: each supported platform carries a notice, served before import starts."""
        body = client.get("/config").json()

        notices = body["copy"]["import"]["platform_notice"]
        assert set(notices) == set(config.setting("import", "supported_platforms"))
        assert all(notices.values())  # every platform actually has copy, not a blank string

    def test_serves_the_import_refusal_and_unsupported_platform_copy(self, client):
        body = client.get("/config").json()

        assert body["copy"]["import"]["refused"]
        assert body["copy"]["import"]["unsupported_platform"]
        assert body["copy"]["import"]["monthly_cap_exceeded"]

    def test_never_serves_the_monthly_cap_the_max_height_or_the_proxy_url(self, client):
        """The house pattern (AC4-style limits already follow it): a server-enforced
        number stays server-only, only its rendered message crosses into public copy."""
        body = client.get("/config").json()

        assert "monthly_cap_bytes" not in body.get("copy", {}).get("import", {})
        assert "max_height_px" not in body.get("copy", {}).get("import", {})
        assert "proxy_url" not in body.get("copy", {}).get("import", {})

    def test_serves_the_part_size_a_browser_needs_to_slice_an_upload_but_not_the_limits(
        self, client
    ):
        body = client.get("/config").json()

        assert body["source_video"]["part_size_bytes"] == 8388608
        assert "max_bytes" not in body["source_video"]
        assert "max_duration_seconds" not in body["source_video"]

    def test_serves_no_blob_store_transfer_tunables_to_the_frontend(self, client):
        """Repair cycle 1, blocker D: server.blob_store.* (the worker's real upload
        memory ceiling) is a server-only tunable, same house pattern as magic_link/jobs/
        credit_ledger/import above — it must never reach /config."""
        body = client.get("/config").json()

        assert "blob_store" not in body

    def test_the_blob_store_transfer_tunables_match_boto3s_own_defaults(self, config):
        """Repair cycle 1, blocker D: these three keys make the worker's ~80 MB memory
        ceiling (multipart_chunksize x max_concurrency) findable and tunable in
        defaults.toml instead of an invisible s3transfer library default — this pins them
        at exactly boto3's own TransferConfig.DEFAULTS (verified against installed
        s3transfer 1.43.95) so behaviour is unchanged, not retuned."""
        assert config.setting("blob_store", "multipart_threshold_bytes") == 8388608
        assert config.setting("blob_store", "multipart_chunksize_bytes") == 8388608
        assert config.setting("blob_store", "max_concurrency") == 10

    def test_the_below_zero_refusal_message_key_exists_and_is_non_empty(self, config):
        """KAN-111 repair, cycle 1: insert_credit_entry's below-zero fallback reads this
        key straight off an injected Config (server.credit_ledger.adjustment_below_zero_
        message) with no default and no I/O of its own. A missing key would surface as a
        raw KeyError in place of BalanceWouldGoNegative — this pins the key's presence
        and non-emptiness, not just its absence from the public /config surface (see
        test_never_serves_server_side_tunables above, which only proves the opposite)."""
        message = config.setting("credit_ledger", "adjustment_below_zero_message")

        assert isinstance(message, str)
        assert message.strip() != ""
