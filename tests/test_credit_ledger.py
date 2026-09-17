from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg
import pytest
from psycopg.errors import CheckViolation, NotNullViolation

from vidrezo.api import store
from vidrezo.domain.credit_ledger import (
    BELOW_ZERO_SQLSTATE,
    BalanceWouldGoNegative,
    UnsafeConnectionForLedgerWrite,
)


class TestBalance:
    def test_the_balance_is_the_sum_of_the_ledger_not_a_stored_column(
        self, clean_database, make_account, ports, config
    ):
        account_id = make_account("creator@example.com")
        with clean_database.connection() as conn:
            store.grant_credits(
                conn, account_id=account_id, amount=10, actor="admin:ops",
                reference_type="admin_note", note="starter grant", now=ports.clock.now(),
                config=config,
            )
            store.insert_adjustment(
                conn, account_id=account_id, amount=-3, actor="admin:ops",
                reference_type="admin_note", note="correcting a mischarge", now=ports.clock.now(),
                refusal_message=config.setting("credit_ledger", "adjustment_below_zero_message"),
                config=config,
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
        self, clean_database, make_account, ports, config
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
                config=config,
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

    def test_an_ad_hoc_entry_with_no_upstream_object_round_trips_with_admin_note_type(
        self, clean_database, make_account, ports, config
    ):
        """KAN-88 repair (decision D-C): reference_type is now NOT NULL — AC2 and ADR
        0001 both read "every entry carries ... a reference" as always-present. An
        entry with nothing upstream to point at (an ad-hoc correction, say) still
        carries an honest value, 'admin_note', rather than NULL. This supersedes the
        old contract this test used to assert (NULL round-trips); reference_id, not
        reference_type, is the column that stays nullable — there is no uuid for an
        admin note to point at."""
        account_id = make_account("creator@example.com")

        with clean_database.connection() as conn:
            store.grant_credits(
                conn, account_id=account_id, amount=5, actor="admin:ops",
                reference_type="admin_note", note="no upstream object here",
                now=ports.clock.now(), config=config,
            )

        with clean_database.connection() as conn:
            [entry] = store.entries_for_account(conn, account_id=account_id)

        _id, _kind, _amount, _actor, reference_type, ref_id, _note, _created_at = entry
        assert reference_type == "admin_note"
        assert ref_id is None

    def test_a_reference_id_pointing_at_nothing_is_still_a_valid_entry(
        self, clean_database, make_account, ports, config
    ):
        """reference_type/reference_id are polymorphic (job, invite, analysis, ...) so the
        column can't carry a real foreign key to any one table — the ledger trusts the
        writer. A dangling reference must not be rejected by the database."""
        account_id = make_account("creator@example.com")
        nowhere = uuid4()

        with clean_database.connection() as conn:
            store.grant_credits(
                conn, account_id=account_id, amount=5, actor="admin:ops",
                reference_type="job", reference_id=nowhere,
                note="references a job row that was never created", now=ports.clock.now(),
                config=config,
            )

        with clean_database.connection() as conn:
            [entry] = store.entries_for_account(conn, account_id=account_id)

        assert entry[4] == "job"
        assert entry[5] == nowhere

    def test_kind_is_restricted_to_the_four_known_values(
        self, clean_database, make_account, ports, config
    ):
        account_id = make_account("creator@example.com")

        with pytest.raises(CheckViolation):
            with clean_database.connection() as conn:
                store.insert_credit_entry(
                    conn, account_id=account_id, kind="bonus", amount=5, actor="admin:ops",
                    reference_type="admin_note", note="not one of the four kinds",
                    now=ports.clock.now(), config=config,
                )

    def test_amount_cannot_be_zero(self, clean_database, make_account, ports, config):
        """A no-op entry proves nothing about the history — the schema refuses it,
        not just convention (migrations/0002_credit_ledger.sql)."""
        account_id = make_account("creator@example.com")

        with pytest.raises(CheckViolation):
            with clean_database.connection() as conn:
                store.insert_credit_entry(
                    conn, account_id=account_id, kind="grant", amount=0, actor="admin:ops",
                    reference_type="admin_note", note="zero", now=ports.clock.now(),
                    config=config,
                )

    def test_actor_is_required(self, clean_database, make_account, ports):
        """AC2: every entry carries an actor. Proven at the schema, not only by every
        store function happening to require the keyword."""
        account_id = make_account("creator@example.com")

        with pytest.raises(NotNullViolation):
            with clean_database.connection() as conn:
                conn.execute(
                    "INSERT INTO credit_entry (id, account_id, kind, amount, actor,"
                    " reference_type, reference_id, note, created_at)"
                    " VALUES (%s, %s, 'grant', 5, NULL, NULL, NULL, 'missing actor', now())",
                    (uuid4(), account_id),
                )

    def test_note_is_required(self, clean_database, make_account, ports):
        """AC2: every entry carries a note. Same reasoning as test_actor_is_required.

        reference_type is filled in with a valid value here (it is NOT NULL since
        KAN-88 repair decision D-C — see test_reference_type_is_required below) so
        this insert fails on exactly the column under test, not on that one too.
        """
        account_id = make_account("creator@example.com")

        with pytest.raises(NotNullViolation):
            with clean_database.connection() as conn:
                conn.execute(
                    "INSERT INTO credit_entry (id, account_id, kind, amount, actor,"
                    " reference_type, reference_id, note, created_at)"
                    " VALUES (%s, %s, 'grant', 5, 'admin:ops', 'admin_note', NULL, NULL, now())",
                    (uuid4(), account_id),
                )

    def test_reference_type_is_required(self, clean_database, make_account, ports):
        """KAN-88 repair (decision D-C): reference_type is NOT NULL — AC2 and ADR 0001
        both read "every entry carries ... a reference" as always-present. Proven at
        the schema (migrations/0008_credit_entry_reference_type_not_null.sql), not
        only by every store function happening to require the keyword."""
        account_id = make_account("creator@example.com")

        with pytest.raises(NotNullViolation):
            with clean_database.connection() as conn:
                conn.execute(
                    "INSERT INTO credit_entry (id, account_id, kind, amount, actor,"
                    " reference_type, reference_id, note, created_at)"
                    " VALUES (%s, %s, 'grant', 5, 'admin:ops', NULL, NULL, 'missing reference"
                    " type', now())",
                    (uuid4(), account_id),
                )


class TestGrant:
    def test_a_grant_raises_the_balance_and_appears_in_the_history_with_its_actor(
        self, clean_database, make_account, ports, config
    ):
        account_id = make_account("creator@example.com")

        with clean_database.connection() as conn:
            store.grant_credits(
                conn, account_id=account_id, amount=20, actor="admin:launch",
                reference_type="admin_note", note="launch bonus", now=ports.clock.now(),
                config=config,
            )

        with clean_database.connection() as conn:
            balance = store.balance_for_account(conn, account_id=account_id)
            [entry] = store.entries_for_account(conn, account_id=account_id)

        assert balance == 20
        assert entry[1] == "grant"
        assert entry[3] == "admin:launch"

    def test_a_grant_on_an_account_with_a_very_large_balance_still_sums_correctly(
        self, clean_database, make_account, ports, config
    ):
        """amount is a 32-bit int column; SUM() must widen so a near-max grant, plus a
        second one, doesn't wrap or truncate."""
        account_id = make_account("creator@example.com")
        near_int32_max = 2_000_000_000

        with clean_database.connection() as conn:
            store.grant_credits(
                conn, account_id=account_id, amount=near_int32_max, actor="admin:ops",
                reference_type="admin_note", note="first large grant", now=ports.clock.now(),
                config=config,
            )
            store.grant_credits(
                conn, account_id=account_id, amount=near_int32_max, actor="admin:ops",
                reference_type="admin_note", note="second large grant", now=ports.clock.now(),
                config=config,
            )

        with clean_database.connection() as conn:
            balance = store.balance_for_account(conn, account_id=account_id)

        assert balance == near_int32_max * 2  # would silently wrap at 32 bits if SUM() didn't widen

    def test_a_grant_is_not_allowed_to_lower_the_balance_below_zero(
        self, clean_database, make_account, ports, config
    ):
        """FIXED (KAN-88 repair, defect 1): insert_credit_entry is the single choke point
        for the below-zero rule, so a "grant" that is actually a large debit is refused
        exactly like an Adjustment — the guard no longer lives only on the Adjustment path.
        """
        account_id = make_account("creator@example.com")
        refusal_message = config.setting("credit_ledger", "adjustment_below_zero_message")

        with clean_database.connection() as conn:
            store.grant_credits(
                conn, account_id=account_id, amount=10, actor="admin:ops",
                reference_type="admin_note", note="starter grant", now=ports.clock.now(),
                config=config,
            )

        # A "grant" that is actually a large debit — refused by insert_credit_entry's
        # below-zero guard, the same one Adjustment goes through.
        with pytest.raises(BalanceWouldGoNegative) as excinfo:
            with clean_database.connection() as conn:
                store.grant_credits(
                    conn, account_id=account_id, amount=-50, actor="admin:ops",
                    reference_type="admin_note", note="mislabeled debit", now=ports.clock.now(),
                    refusal_message=refusal_message, config=config,
                )
        assert str(excinfo.value) == refusal_message

        with clean_database.connection() as conn:
            balance = store.balance_for_account(conn, account_id=account_id)
            entries = store.entries_for_account(conn, account_id=account_id)

        assert balance == 10  # unchanged — the mislabeled debit never wrote a row
        assert len(entries) == 1

    def test_a_negative_grant_that_would_stay_non_negative_is_still_refused(
        self, clean_database, make_account, ports, config
    ):
        """FIXED (KAN-88 repair, defect 1): a negative Grant is refused even when the
        resulting balance would stay non-negative — the below-zero guard alone would let
        this one through (110 - 10 = 100 >= 0), but a Grant with a negative amount is a
        contradiction in terms, not a business outcome, so the database's kind/sign CHECK
        constraint (migrations/0004_credit_entry_signs.sql) refuses it outright.
        """
        account_id = make_account("creator@example.com")

        with clean_database.connection() as conn:
            store.grant_credits(
                conn, account_id=account_id, amount=110, actor="admin:ops",
                reference_type="admin_note", note="starter grant", now=ports.clock.now(),
                config=config,
            )

        with pytest.raises(CheckViolation):
            with clean_database.connection() as conn:
                store.grant_credits(
                    conn, account_id=account_id, amount=-10, actor="admin:ops",
                    reference_type="admin_note", note="mislabeled small debit",
                    now=ports.clock.now(), config=config,
                )

        with clean_database.connection() as conn:
            balance = store.balance_for_account(conn, account_id=account_id)

        assert balance == 110  # unchanged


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
                    reference_type="admin_note", note="correcting a mischarge",
                    now=ports.clock.now(), refusal_message=refusal_message, config=config,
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
                reference_type="admin_note", note="zeroing out", now=ports.clock.now(),
                refusal_message=config.setting("credit_ledger", "adjustment_below_zero_message"),
                config=config,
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
                        reference_type="admin_note", note="concurrent spend",
                        now=ports.clock.now(), refusal_message=refusal_message, config=config,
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

    def test_concurrent_adjustments_hold_under_much_higher_contention(
        self, clean_database, make_account, grant_credits, ports, config
    ):
        """The 5-thread version above leaves room to wonder whether it passes because the
        lock works or because 5 threads rarely collide. Widen the field: 40 racers for 10
        spendable units makes an accidental pass (without real serialisation) astronomically
        unlikely — see test_an_autocommit_connection_defeats_the_advisory_lock below, where
        the *same* harness with only the transaction scope removed reliably overspends."""
        account_id = make_account("creator@example.com")
        grant_credits(account_id, 10)
        refusal_message = config.setting("credit_ledger", "adjustment_below_zero_message")

        def spend() -> bool:
            try:
                with clean_database.connection() as conn:
                    store.insert_adjustment(
                        conn, account_id=account_id, amount=-1, actor="admin:ops",
                        reference_type="admin_note", note="high-contention spend",
                        now=ports.clock.now(), refusal_message=refusal_message, config=config,
                    )
                return True
            except BalanceWouldGoNegative:
                return False

        with ThreadPoolExecutor(max_workers=40) as pool:
            results = list(pool.map(lambda _: spend(), range(40)))

        with clean_database.connection() as conn:
            balance = store.balance_for_account(conn, account_id=account_id)

        assert results.count(True) == 10
        assert balance == 0

    def test_an_autocommit_connection_is_refused_outright_not_allowed_to_race(
        self, clean_database, make_account, grant_credits, ports, config
    ):
        """FIXED (KAN-88 repair, defect 2): insert_adjustment's below-zero guard used to be
        a documented precondition ("must run inside a real transaction") that nothing
        enforced — an autocommit connection silently defeated the advisory lock and
        overdrew the account under load (this is the same 40-thread harness as
        test_concurrent_adjustments_hold_under_much_higher_contention, with only
        conn.autocommit = True added). It is now enforced, not conventional: a
        negative-amount write on an autocommit connection is refused outright, before the
        balance is even read, so none of the 40 racers can succeed and the balance never
        moves.
        """
        account_id = make_account("creator@example.com")
        grant_credits(account_id, 10)
        refusal_message = config.setting("credit_ledger", "adjustment_below_zero_message")

        def spend() -> bool:
            try:
                with clean_database.connection() as conn:
                    conn.autocommit = True  # the only change from the contention test above
                    store.insert_adjustment(
                        conn, account_id=account_id, amount=-1, actor="admin:ops",
                        reference_type="admin_note", note="autocommit spend",
                        now=ports.clock.now(), refusal_message=refusal_message, config=config,
                    )
                return True
            except UnsafeConnectionForLedgerWrite:
                return False

        with ThreadPoolExecutor(max_workers=40) as pool:
            results = list(pool.map(lambda _: spend(), range(40)))

        with clean_database.connection() as conn:
            balance = store.balance_for_account(conn, account_id=account_id)

        assert results.count(True) == 0  # every attempt refused outright, none raced
        assert balance == 10  # unchanged


class TestRefusalMessageDefaultsFromConfig:
    """KAN-111: refusal_message is optional on grant_credits/insert_credit_entry — only
    insert_adjustment makes it mandatory. A caller that omits it used to get a raw
    ValueError on the precondition path and a raw psycopg DatabaseError on the trigger
    backstop path, instead of BalanceWouldGoNegative on either. Both raise sites now
    fall back to the same config-sourced default (adjustment_below_zero_message) when
    refusal_message is None, so the docstring's promise — the identical exception on
    both the normal path and the backstop path — holds even when nothing supplies the
    string. The third test below proves the other half of that promise: the
    trigger-backstop path also maps correctly when refusal_message *is* supplied.
    """

    def test_the_precondition_check_raises_the_domain_exception_not_valueerror_when_omitted(
        self, clean_database, make_account, grant_credits, ports, config
    ):
        """The non-racing path: would_go_negative is decided from a balance read inside
        this same call, no staleness involved. Before the fix this raised ValueError."""
        account_id = make_account("creator@example.com")
        grant_credits(account_id, 10)
        refusal_message = config.setting("credit_ledger", "adjustment_below_zero_message")

        with pytest.raises(BalanceWouldGoNegative) as excinfo:
            with clean_database.connection() as conn:
                # The pool doesn't reset connection-level state between checkouts, and
                # another test in this file deliberately leaves a pooled connection with
                # autocommit=True — this test needs a real transaction, so it cannot
                # assume the flag's value on a reused one.
                conn.autocommit = False
                store.insert_credit_entry(
                    conn, account_id=account_id, kind="adjustment", amount=-11,
                    actor="admin:ops", reference_type="admin_note",
                    note="no refusal_message supplied", now=ports.clock.now(),
                    config=config,
                )
        assert str(excinfo.value) == refusal_message  # config default, not empty/None

        with clean_database.connection() as conn:
            balance = store.balance_for_account(conn, account_id=account_id)
        assert balance == 10  # unchanged — the refused write never landed

    def test_the_trigger_backstop_maps_to_the_domain_exception_when_the_message_is_omitted(
        self, clean_database, make_account, grant_credits, ports, config, monkeypatch
    ):
        """Drives the exact divergence KAN-111 was filed for: insert_credit_entry's own
        precondition check must see a *safe* balance so it walks past the precondition
        raise and reaches the actual INSERT, where the trigger — checking live committed
        state, not the precondition's stale read — refuses it. That staleness is forced
        deterministically, not by hoping a race lands: `balance_for_account` (the exact
        call insert_credit_entry's precondition makes) is monkeypatched so that, after it
        captures the true balance, it commits an independent negative write on a second,
        separate connection — bypassing insert_credit_entry entirely, so it never takes
        the advisory lock — before handing the now-stale balance back. Same stale-read
        shape as TestNoOverdraftTrigger.test_the_trigger_refuses_a_write_whose_
        precondition_check_used_a_stale_balance above, except driven through
        insert_credit_entry itself, with refusal_message omitted, so only the trigger's
        SQLSTATE mapping decides what the caller sees.
        """
        account_id = make_account("creator@example.com")
        grant_credits(account_id, 10)
        refusal_message = config.setting("credit_ledger", "adjustment_below_zero_message")

        real_balance_for_account = store.balance_for_account

        def stale_balance_for_account(conn, *, account_id):
            balance = real_balance_for_account(conn, account_id=account_id)
            with clean_database.connection() as other_conn:
                other_conn.execute(
                    "INSERT INTO credit_entry (id, account_id, kind, amount, actor,"
                    " reference_type, reference_id, note, created_at)"
                    " VALUES (%s, %s, 'adjustment', -8, 'racer', 'admin_note', NULL,"
                    " 'lands inside the precondition window', now())",
                    (uuid4(), account_id),
                )
            return balance  # the reading insert_credit_entry's precondition acts on is now stale

        monkeypatch.setattr(store, "balance_for_account", stale_balance_for_account)

        with pytest.raises(BalanceWouldGoNegative) as excinfo:
            with clean_database.connection() as conn:
                conn.autocommit = False  # see the sibling test above — pooled connections leak this
                store.insert_credit_entry(
                    conn, account_id=account_id, kind="adjustment", amount=-7,
                    actor="admin:ops", reference_type="admin_note",
                    note="stale precondition, no refusal_message", now=ports.clock.now(),
                    config=config,
                )  # refusal_message omitted — exactly the gap KAN-111 closes
        assert str(excinfo.value) == refusal_message  # config default, not a DatabaseError

        monkeypatch.undo()  # stop stealing an extra -8 on every future balance read
        with clean_database.connection() as conn:
            balance = store.balance_for_account(conn, account_id=account_id)
        assert balance == 2  # only the -8 racer landed; the stale-precondition write did not

    def test_the_trigger_backstop_maps_to_the_domain_exception_when_the_message_is_supplied(
        self, clean_database, make_account, grant_credits, ports, config, monkeypatch
    ):
        """R2 should-fix (repair cycle 1): the sibling test above proves the fallback
        half of "identical exception on both paths"; this proves the caller-supplied
        half against the real trigger too — before this, only the precondition path
        (TestAdjustment/TestGrant) exercised a supplied refusal_message end-to-end, and
        the trigger-backstop except block's `and refusal_message is not None` clause
        (removed in the original KAN-111 fix) had never been driven by a passing test.
        Reuses the exact same forced-race mechanism as the sibling test — monkeypatch
        `balance_for_account` to land an independent bypass write inside
        insert_credit_entry's own read-then-insert window — but supplies a
        refusal_message distinct from the config default, so a pass cannot be an
        accident of both strings happening to match.
        """
        account_id = make_account("creator@example.com")
        grant_credits(account_id, 10)
        custom_message = "a caller-supplied message, not the config default"

        real_balance_for_account = store.balance_for_account

        def stale_balance_for_account(conn, *, account_id):
            balance = real_balance_for_account(conn, account_id=account_id)
            with clean_database.connection() as other_conn:
                other_conn.execute(
                    "INSERT INTO credit_entry (id, account_id, kind, amount, actor,"
                    " reference_type, reference_id, note, created_at)"
                    " VALUES (%s, %s, 'adjustment', -8, 'racer', 'admin_note', NULL,"
                    " 'lands inside the precondition window', now())",
                    (uuid4(), account_id),
                )
            return balance

        monkeypatch.setattr(store, "balance_for_account", stale_balance_for_account)

        with pytest.raises(BalanceWouldGoNegative) as excinfo:
            with clean_database.connection() as conn:
                conn.autocommit = False
                store.insert_credit_entry(
                    conn, account_id=account_id, kind="adjustment", amount=-7,
                    actor="admin:ops", reference_type="admin_note",
                    note="stale precondition, refusal_message supplied",
                    now=ports.clock.now(), refusal_message=custom_message, config=config,
                )
        assert str(excinfo.value) == custom_message  # the caller's string, not the config default

        monkeypatch.undo()
        with clean_database.connection() as conn:
            balance = store.balance_for_account(conn, account_id=account_id)
        assert balance == 2  # only the -8 racer landed; the stale-precondition write did not


class TestNoOverdraftTrigger:
    """KAN-88 repair, decision D-A: a BEFORE INSERT trigger (migrations/0007) is the
    database-level backstop insert_credit_entry's Python guard cannot be. These tests
    exercise raw SQL directly against the pool, deliberately not going through
    insert_credit_entry — that bypass is exactly what the trigger has to survive.
    """

    def test_a_raw_sql_insert_that_bypasses_insert_credit_entry_is_still_refused(
        self, clean_database, make_account, grant_credits, ports
    ):
        """Reproduces exploit 1 verbatim: a raw INSERT on the store's own pool
        connection, kind='adjustment', never going through insert_credit_entry at
        all. Before migrations/0007 this reached the table and drove the balance
        negative — nothing in the schema stopped it. Now the trigger does."""
        account_id = make_account("creator@example.com")
        grant_credits(account_id, 100)

        with pytest.raises(psycopg.Error) as excinfo:
            with clean_database.connection() as conn:
                conn.execute(
                    "INSERT INTO credit_entry (id, account_id, kind, amount, actor,"
                    " reference_type, reference_id, note, created_at)"
                    " VALUES (%s, %s, 'adjustment', -500, 'raw-sql-bypass', 'admin_note',"
                    " NULL, 'exploit 1 reproduction', now())",
                    (uuid4(), account_id),
                )
        assert excinfo.value.sqlstate == BELOW_ZERO_SQLSTATE

        with clean_database.connection() as conn:
            balance = store.balance_for_account(conn, account_id=account_id)
        assert balance == 100  # unchanged — the bypassing write never landed

    def test_the_trigger_alone_does_not_stop_a_true_concurrent_race(
        self, clean_database, make_account, grant_credits, ports
    ):
        """Proves decision D-B rather than asserting it: the trigger is not a
        substitute for the advisory lock. Two raw-SQL inserts (again bypassing
        insert_credit_entry, so neither takes the lock) are driven through two
        separate, still-open transactions: the second one's INSERT — and its
        BEFORE INSERT trigger — runs and commits while the first transaction is
        still open. Under READ COMMITTED the second trigger's SUM cannot see the
        first transaction's uncommitted row, so it sees the same starting balance
        the first one did. Both pass the trigger; both commit; the account ends up
        overdrawn. This is deterministic (nesting guarantees the ordering), not a
        timing-dependent flake — it doesn't need real thread concurrency to show
        the same READ COMMITTED gap that thread concurrency would.
        """
        account_id = make_account("creator@example.com")
        grant_credits(account_id, 10)

        insert_sql = (
            "INSERT INTO credit_entry (id, account_id, kind, amount, actor,"
            " reference_type, reference_id, note, created_at)"
            " VALUES (%s, %s, 'adjustment', -6, 'racer', 'admin_note', NULL,"
            " 'concurrent racer', now())"
        )

        with clean_database.connection() as conn_first:  # opened, not yet committed
            # The pool doesn't reset connection-level state between checkouts, and
            # elsewhere in this file a test deliberately sets autocommit=True on a
            # pooled connection — this test's proof depends on a real open
            # transaction, so it cannot assume the flag's value on a reused one.
            conn_first.autocommit = False
            conn_first.execute(insert_sql, (uuid4(), account_id))

            # Fully commits while conn_first's transaction is still open, so its
            # trigger's SUM cannot see conn_first's not-yet-committed row.
            with clean_database.connection() as conn_second:
                conn_second.autocommit = False
                conn_second.execute(insert_sql, (uuid4(), account_id))
            # conn_second committed here — both triggers checked against balance=10.

        # conn_first commits here.

        with clean_database.connection() as conn:
            balance = store.balance_for_account(conn, account_id=account_id)
        assert balance == -2  # 10 - 6 - 6: the trigger alone let both through

    def test_the_trigger_refuses_a_write_whose_precondition_check_used_a_stale_balance(
        self, clean_database, make_account, grant_credits, ports
    ):
        """Exploit 2, as filed, was a connection shared across concurrent callers
        where one issues a manual commit() mid-call. That exact shape is not
        reachable through this codebase as built: every caller borrows its own
        connection from the pool (tests/conftest.py's `grant_credits` and every
        store call here), and a single psycopg Connection is not safe to drive
        from two callers at once regardless — sharing one to force a mid-call
        commit would be testing a usage pattern the codebase doesn't have, not the
        system as built. So this does not reproduce that literal mechanism.

        What it does prove is the failure mode migrations/0007's comment names as
        exploit 2's closure: "the trigger reads live committed state at insert
        time, so a stale Python-side read cannot get past it." A caller reads the
        balance (10), decides a -7 write is safe (10 - 7 = 3 >= 0) — that read is
        now stale, because a second, independent -8 write commits before the first
        write reaches the table. The trigger checks the *live* balance (2) at
        insert time, not the balance the caller's precondition saw, and refuses.
        """
        account_id = make_account("creator@example.com")
        grant_credits(account_id, 10)

        with clean_database.connection() as conn:
            stale_balance = store.balance_for_account(conn, account_id=account_id)
        assert stale_balance == 10  # what a caller's precondition check would see

        # An independent write lands and commits before the "safe" write below does.
        with clean_database.connection() as conn:
            conn.execute(
                "INSERT INTO credit_entry (id, account_id, kind, amount, actor,"
                " reference_type, reference_id, note, created_at)"
                " VALUES (%s, %s, 'adjustment', -8, 'racer', 'admin_note', NULL,"
                " 'lands first', now())",
                (uuid4(), account_id),
            )

        # The write the stale read of 10 said was safe (10 - 7 = 3 >= 0) — the live
        # balance is actually 2, and 2 - 7 = -5, so the trigger refuses it.
        with pytest.raises(psycopg.Error) as excinfo:
            with clean_database.connection() as conn:
                conn.execute(
                    "INSERT INTO credit_entry (id, account_id, kind, amount, actor,"
                    " reference_type, reference_id, note, created_at)"
                    " VALUES (%s, %s, 'adjustment', -7, 'racer', 'admin_note', NULL,"
                    " 'stale precondition', now())",
                    (uuid4(), account_id),
                )
        assert excinfo.value.sqlstate == BELOW_ZERO_SQLSTATE

        with clean_database.connection() as conn:
            balance = store.balance_for_account(conn, account_id=account_id)
        assert balance == 2  # only the -8 landed; the stale-precondition write did not


class TestAppendOnly:
    def test_updating_a_ledger_row_is_rejected_by_the_database(
        self, clean_database, make_account, ports, config
    ):
        account_id = make_account("creator@example.com")
        with clean_database.connection() as conn:
            entry_id = store.grant_credits(
                conn, account_id=account_id, amount=5, actor="admin:ops",
                reference_type="admin_note", note="seed", now=ports.clock.now(),
                config=config,
            )

        with pytest.raises(Exception, match="append-only"):
            with clean_database.connection() as conn:
                conn.execute("UPDATE credit_entry SET amount = 999 WHERE id = %s", (entry_id,))

        with clean_database.connection() as conn:
            balance = store.balance_for_account(conn, account_id=account_id)
        assert balance == 5  # the rejected UPDATE changed nothing

    def test_deleting_a_ledger_row_is_rejected_by_the_database(
        self, clean_database, make_account, ports, config
    ):
        account_id = make_account("creator@example.com")
        with clean_database.connection() as conn:
            entry_id = store.grant_credits(
                conn, account_id=account_id, amount=5, actor="admin:ops",
                reference_type="admin_note", note="seed", now=ports.clock.now(),
                config=config,
            )

        with pytest.raises(Exception, match="append-only"):
            with clean_database.connection() as conn:
                conn.execute("DELETE FROM credit_entry WHERE id = %s", (entry_id,))

        with clean_database.connection() as conn:
            entries = store.entries_for_account(conn, account_id=account_id)
        assert len(entries) == 1  # the rejected DELETE changed nothing

    def test_truncate_bypasses_the_row_level_append_only_trigger(
        self, clean_database, make_account, ports, config
    ):
        """FINDING, not a requirement violation: migration 0002 defines BEFORE UPDATE/DELETE
        FOR EACH ROW triggers. Postgres never fires row-level triggers for TRUNCATE — only a
        statement-level ON TRUNCATE trigger would catch it, and none exists here. So this
        table is only update/delete-proof, not truncate-proof. In production nothing issues
        TRUNCATE against credit_entry today, but this test suite's own `clean_database`
        fixture does, between every test — proof that the append-only guarantee, as built,
        has a hole wide enough to drive a table wipe through, for anyone who ever gets
        TRUNCATE privilege on this table (a migration, an ops script, a careless console
        session). If the append-only invariant is meant to hold against that too, it needs a
        second, statement-level trigger; this test will start failing the day one is added,
        which is the point."""
        account_id = make_account("creator@example.com")
        with clean_database.connection() as conn:
            store.grant_credits(
                conn, account_id=account_id, amount=5, actor="admin:ops",
                reference_type="admin_note", note="seed", now=ports.clock.now(),
                config=config,
            )

        with clean_database.connection() as conn:
            conn.execute("TRUNCATE credit_entry")  # does NOT raise — the gap

        with clean_database.connection() as conn:
            entries = store.entries_for_account(conn, account_id=account_id)
        assert entries == []  # the whole history is gone; nothing stopped it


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

    def test_refuses_a_session_whose_account_is_no_longer_active(
        self, clean_database, client, sign_in_as
    ):
        """A session survives a status change (no cascade fires on an UPDATE), so this is
        the realistic shape of "a deleted account" here: account_for_session's join filters
        on status = 'active', so a suspended or tombstoned account must be refused even
        though its session row is still, technically, unexpired."""
        account_id = sign_in_as("creator@example.com")
        assert client.get("/account").status_code == 200  # sanity: the session works first

        with clean_database.connection() as conn:
            conn.execute("UPDATE account SET status = 'suspended' WHERE id = %s", (account_id,))

        assert client.get("/account").status_code == 401

    def test_balance_reflects_every_write_not_a_snapshot_taken_once(
        self, client, sign_in_as, grant_credits
    ):
        """Guards against a cached or memoized balance: two grants, two reads, two different
        numbers — each GET must recompute from the ledger as it stands right now."""
        account_id = sign_in_as("creator@example.com")

        grant_credits(account_id, 5)
        first = client.get("/account").json()

        grant_credits(account_id, 5)
        second = client.get("/account").json()

        assert first["balance"] == 5
        assert second["balance"] == 10  # not still 5 — the second GET is not served from a cache

    def test_a_very_large_balance_is_read_back_correctly(self, client, sign_in_as, grant_credits):
        account_id = sign_in_as("creator@example.com")
        near_int32_max = 2_000_000_000

        grant_credits(account_id, near_int32_max)

        assert client.get("/account").json()["balance"] == near_int32_max


class TestRetentionLookup:
    def test_returns_none_for_an_account_that_no_longer_exists(self, clean_database):
        """Exercises the defensive branch in GET /account ("the session outlived the account
        row") directly at the store seam. It is effectively unreachable through the live API
        today: session.account_id has ON DELETE CASCADE, so deleting the account row also
        deletes any session that would have let a request past get_current_account in the
        first place, and a soft-delete (status != 'active') is already refused one step
        earlier, by account_for_session. Until there is a hard-delete path that can leave a
        session dangling, this branch is defence with no live caller — worth knowing, not
        worth pretending is proven end-to-end."""
        with clean_database.connection() as conn:
            retention = store.retention_for_account(conn, account_id=uuid4())

        assert retention is None
