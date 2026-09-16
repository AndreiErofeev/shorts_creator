from concurrent.futures import ThreadPoolExecutor

import pytest

from vidrezo.api import store
from vidrezo.domain.credit_ledger import BalanceWouldGoNegative


class TestBalance:
    def test_the_balance_is_the_sum_of_the_ledger_not_a_stored_column(
        self, clean_database, make_account, ports, config
    ):
        account_id = make_account("creator@example.com")
        with clean_database.connection() as conn:
            store.grant_credits(
                conn, account_id=account_id, amount=10, actor="admin:ops",
                note="starter grant", now=ports.clock.now(),
            )
            store.insert_adjustment(
                conn, account_id=account_id, amount=-3, actor="admin:ops",
                note="correcting a mischarge", now=ports.clock.now(),
                refusal_message=config.setting("credit_ledger", "adjustment_below_zero_message"),
            )

        with clean_database.connection() as conn:
            balance = store.balance_for_account(conn, account_id=account_id)

        assert balance == 7

    def test_account_has_no_balance_column_the_ledger_is_the_only_source(self, clean_database):
        with clean_database.connection() as conn:
            columns = {
                row[0]
                for row in conn.execute(
                    "SELECT column_name FROM information_schema.columns"
                    " WHERE table_name = 'account'"
                ).fetchall()
            }

        assert "balance" not in columns


class TestLedgerEntry:
    def test_an_entry_carries_kind_amount_actor_reference_and_note(
        self, clean_database, make_account, ports
    ):
        account_id = make_account("creator@example.com")
        reference_id = make_account("referenced-by-invite@example.com")

        with clean_database.connection() as conn:
            store.grant_credits(
                conn,
                account_id=account_id,
                amount=5,
                actor="admin:ops",
                reference_type="invite",
                reference_id=reference_id,
                note="invite bonus",
                now=ports.clock.now(),
            )

        with clean_database.connection() as conn:
            [entry] = store.entries_for_account(conn, account_id=account_id)

        _id, kind, amount, actor, reference_type, ref_id, note, _created_at = entry
        assert kind == "grant"
        assert amount == 5
        assert actor == "admin:ops"
        assert reference_type == "invite"
        assert ref_id == reference_id
        assert note == "invite bonus"


class TestGrant:
    def test_a_grant_raises_the_balance_and_appears_in_the_history_with_its_actor(
        self, clean_database, make_account, ports
    ):
        account_id = make_account("creator@example.com")

        with clean_database.connection() as conn:
            store.grant_credits(
                conn, account_id=account_id, amount=20, actor="admin:launch",
                note="launch bonus", now=ports.clock.now(),
            )

        with clean_database.connection() as conn:
            balance = store.balance_for_account(conn, account_id=account_id)
            [entry] = store.entries_for_account(conn, account_id=account_id)

        assert balance == 20
        assert entry[1] == "grant"
        assert entry[3] == "admin:launch"


class TestAdjustment:
    def test_an_adjustment_that_would_go_below_zero_is_refused_not_clamped(
        self, clean_database, make_account, grant_credits, ports, config
    ):
        account_id = make_account("creator@example.com")
        grant_credits(account_id, 10)
        refusal_message = config.setting("credit_ledger", "adjustment_below_zero_message")

        with pytest.raises(BalanceWouldGoNegative) as excinfo:
            with clean_database.connection() as conn:
                store.insert_adjustment(
                    conn, account_id=account_id, amount=-11, actor="admin:ops",
                    note="correcting a mischarge", now=ports.clock.now(),
                    refusal_message=refusal_message,
                )
        assert str(excinfo.value) == refusal_message  # the configured copy, not a code string

        with clean_database.connection() as conn:
            balance = store.balance_for_account(conn, account_id=account_id)
            entries = store.entries_for_account(conn, account_id=account_id)

        assert balance == 10
        assert len(entries) == 1  # only the original grant — nothing was written

    def test_an_adjustment_that_lands_on_exactly_zero_is_allowed(
        self, clean_database, make_account, grant_credits, ports, config
    ):
        account_id = make_account("creator@example.com")
        grant_credits(account_id, 10)

        with clean_database.connection() as conn:
            store.insert_adjustment(
                conn, account_id=account_id, amount=-10, actor="admin:ops",
                note="zeroing out", now=ports.clock.now(),
                refusal_message=config.setting("credit_ledger", "adjustment_below_zero_message"),
            )

        with clean_database.connection() as conn:
            balance = store.balance_for_account(conn, account_id=account_id)

        assert balance == 0

    def test_concurrent_adjustments_never_take_the_balance_below_zero(
        self, clean_database, make_account, grant_credits, ports, config
    ):
        """The below-zero check is read-balance-then-insert; a race would let two
        concurrent Adjustments both read the same balance and both succeed. A
        transaction-scoped advisory lock keyed on the account serialises them.
        """
        account_id = make_account("creator@example.com")
        grant_credits(account_id, 10)
        refusal_message = config.setting("credit_ledger", "adjustment_below_zero_message")

        def spend() -> bool:
            try:
                with clean_database.connection() as conn:
                    store.insert_adjustment(
                        conn, account_id=account_id, amount=-3, actor="admin:ops",
                        note="concurrent spend", now=ports.clock.now(),
                        refusal_message=refusal_message,
                    )
                return True
            except BalanceWouldGoNegative:
                return False

        with ThreadPoolExecutor(max_workers=5) as pool:
            results = list(pool.map(lambda _: spend(), range(5)))

        with clean_database.connection() as conn:
            balance = store.balance_for_account(conn, account_id=account_id)

        assert results.count(True) == 3  # floor(10 / 3): exactly three of five fit
        assert balance == 1
        assert balance >= 0


class TestAppendOnly:
    def test_updating_a_ledger_row_is_rejected_by_the_database(
        self, clean_database, make_account, ports
    ):
        account_id = make_account("creator@example.com")
        with clean_database.connection() as conn:
            entry_id = store.grant_credits(
                conn, account_id=account_id, amount=5, actor="admin:ops",
                note="seed", now=ports.clock.now(),
            )

        with pytest.raises(Exception, match="append-only"):
            with clean_database.connection() as conn:
                conn.execute("UPDATE credit_entry SET amount = 999 WHERE id = %s", (entry_id,))

        with clean_database.connection() as conn:
            balance = store.balance_for_account(conn, account_id=account_id)
        assert balance == 5  # the rejected UPDATE changed nothing

    def test_deleting_a_ledger_row_is_rejected_by_the_database(
        self, clean_database, make_account, ports
    ):
        account_id = make_account("creator@example.com")
        with clean_database.connection() as conn:
            entry_id = store.grant_credits(
                conn, account_id=account_id, amount=5, actor="admin:ops",
                note="seed", now=ports.clock.now(),
            )

        with pytest.raises(Exception, match="append-only"):
            with clean_database.connection() as conn:
                conn.execute("DELETE FROM credit_entry WHERE id = %s", (entry_id,))

        with clean_database.connection() as conn:
            entries = store.entries_for_account(conn, account_id=account_id)
        assert len(entries) == 1  # the rejected DELETE changed nothing


class TestAccountEndpoint:
    def test_shows_balance_and_retention_days_read_from_the_server(
        self, client, sign_in_as, grant_credits
    ):
        account_id = sign_in_as("creator@example.com")
        grant_credits(account_id, 15)

        response = client.get("/account")

        assert response.status_code == 200
        body = response.json()
        assert body["balance"] == 15
        assert body["source_video_retention_days"] == 7
        assert body["clip_retention_days"] == 7

    def test_refuses_an_anonymous_request(self, client):
        assert client.get("/account").status_code == 401
