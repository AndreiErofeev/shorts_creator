class TestMagicLinkRequest:
    def test_accepts_an_address_with_no_account_without_saying_so(self, client, make_account):
        make_account("known@example.com")

        unknown = client.post("/auth/magic-link", json={"email": "stranger@example.com"})
        known = client.post("/auth/magic-link", json={"email": "known@example.com"})

        assert unknown.status_code == 202
        assert (known.status_code, known.json()) == (unknown.status_code, unknown.json())

    def test_rejects_something_that_is_not_an_address(self, client):
        response = client.post("/auth/magic-link", json={"email": "not-an-address"})

        assert response.status_code == 422

    def test_the_api_sends_no_mail_itself(self, client, mailer, queue):
        client.post("/auth/magic-link", json={"email": "creator@example.com"})

        assert mailer.sent == []
        assert len(queue.bodies(kind="mail")) == 1

    def test_a_second_request_queues_a_second_link(self, client, queue):
        client.post("/auth/magic-link", json={"email": "creator@example.com"})
        client.post("/auth/magic-link", json={"email": "creator@example.com"})

        assert len(queue.bodies(kind="mail")) == 2


class TestMagicLinkDelivery:
    def test_the_mail_reaches_the_mailer_only_once_the_job_runs(
        self, client, mailer, drain, make_account
    ):
        make_account("creator@example.com")
        client.post("/auth/magic-link", json={"email": "creator@example.com"})
        assert mailer.sent == []

        drain()

        assert mailer.only().to == "creator@example.com"

    def test_the_mail_carries_a_link_to_the_sign_in_screen(
        self, client, mailer, drain, make_account, config
    ):
        make_account("creator@example.com")
        client.post("/auth/magic-link", json={"email": "creator@example.com"})

        drain()

        base = config.setting("web", "base_url") + config.setting("web", "sign_in_path")
        assert f"{base}?token=" in mailer.only().body

    def test_an_address_with_no_account_is_told_so_instead_of_given_a_link(
        self, client, mailer, drain, config
    ):
        client.post("/auth/magic-link", json={"email": "stranger@example.com"})

        drain()

        assert mailer.only().subject == config.setting("mail", "no_account", "subject")
        assert "?token=" not in mailer.only().body

    def test_a_redelivered_job_does_not_send_a_second_mail(
        self, client, mailer, queue, drain, make_account
    ):
        make_account("creator@example.com")
        client.post("/auth/magic-link", json={"email": "creator@example.com"})
        drain()

        queue.redeliver_all()
        drain()

        assert len(mailer.sent) == 1

    def test_visibility_is_extended_while_the_job_runs(self, client, queue, drain, config):
        client.post("/auth/magic-link", json={"email": "creator@example.com"})

        drain()

        assert queue.visibility_extensions == [
            ("receipt-1", config.setting("jobs", "visibility_seconds"))
        ]


class TestMailJobFailure:
    def test_a_mailer_failure_dead_letters_the_job_rather_than_looping(
        self, client, mailer, queue, drain
    ):
        mailer.fail_with = RuntimeError("smtp refused the message")
        client.post("/auth/magic-link", json={"email": "creator@example.com"})

        drain()

        assert [reason for _, reason in queue.dead_lettered] != []
        assert "smtp refused the message" in queue.dead_lettered[0][1]
        assert queue.bodies(kind="mail") == []

    def test_a_failed_job_is_terminal_and_does_not_run_again_on_redelivery(
        self, client, mailer, queue, drain
    ):
        mailer.fail_with = RuntimeError("smtp refused the message")
        client.post("/auth/magic-link", json={"email": "creator@example.com"})
        drain()
        mailer.fail_with = None

        _redrive(queue)
        drain()

        assert mailer.sent == []


def _redrive(queue):
    """SQS redrive: the dead-lettered message comes back, body intact."""
    body, _ = queue.dead_lettered[0]
    queue.enqueue(body)
