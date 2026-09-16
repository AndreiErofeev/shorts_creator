from vidrezo.jobs.runner import JobRunner


class TestHandlerFailure:
    def test_a_handler_that_poisons_its_transaction_still_reaches_a_terminal_state(
        self, client, clean_database, ports, config, queue
    ):
        """The runner owns the terminal transition, so a wrecked handler cannot keep it."""

        def break_the_transaction(context):
            context.conn.execute("SELECT * FROM a_table_that_does_not_exist")

        runner = JobRunner(
            pool=clean_database,
            ports=ports,
            config=config,
            handlers={"mail": break_the_transaction},
        )
        client.post("/auth/magic-link", json={"email": "creator@example.com"})

        runner.drain()

        assert len(queue.dead_lettered) == 1
        assert queue.bodies(kind="mail") == []
