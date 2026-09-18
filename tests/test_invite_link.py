from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import uuid4

import pytest

from vidrezo.api import store
from vidrezo.domain.invite_link import InviteLinkUnusable, identity_key_for


class TestInviteLinkCreation:
    def test_creates_a_link_with_a_positive_grant(self, clean_database, ports):
        with clean_database.connection() as conn:
            link_id = store.create_invite_link(
                conn,
                credit_grant_amount=25,
                source_video_retention_days=14,
                clip_retention_days=14,
                feature_flags=["hooks"],
                max_uses=5,
                expires_at=ports.clock.now() + timedelta(days=30),
                now=ports.clock.now(),
            )

        assert link_id is not None

    @pytest.mark.parametrize("amount", [0, -5])
    def test_refuses_a_non_positive_grant_amount(self, clean_database, ports, amount):
        """D12: closes the below-zero refusal path at its source, so a Grant's amount
        is never negative by the time it could reach the ledger through redemption."""
        with clean_database.connection() as conn, pytest.raises(ValueError):
            store.create_invite_link(
                conn,
                credit_grant_amount=amount,
                source_video_retention_days=14,
                clip_retention_days=14,
                feature_flags=[],
                max_uses=1,
                expires_at=ports.clock.now() + timedelta(days=30),
                now=ports.clock.now(),
            )

    def test_refuses_a_non_positive_max_uses(self, clean_database, ports):
        with clean_database.connection() as conn, pytest.raises(ValueError):
            store.create_invite_link(
                conn,
                credit_grant_amount=10,
                source_video_retention_days=14,
                clip_retention_days=14,
                feature_flags=[],
                max_uses=0,
                expires_at=ports.clock.now() + timedelta(days=30),
                now=ports.clock.now(),
            )


class TestRedemptionSignsInAndGrants:
    def test_redeeming_creates_an_account_signs_in_and_grants_through_the_ledger(
        self, client, create_invite_link
    ):
        link_id = create_invite_link(credit_grant_amount=30)

        response = client.post(f"/invite/{link_id}/redeem", json={"email": "tester@example.com"})

        assert response.status_code == 200
        assert client.get("/auth/me").json()["email"] == "tester@example.com"
        assert client.get("/account").json()["balance"] == 30

    def test_redemption_applies_the_links_retention_policy_to_a_new_account(
        self, client, create_invite_link
    ):
        link_id = create_invite_link(source_video_retention_days=21, clip_retention_days=3)

        client.post(f"/invite/{link_id}/redeem", json={"email": "tester@example.com"})

        account = client.get("/account").json()
        assert account["source_video_retention_days"] == 21
        assert account["clip_retention_days"] == 3

    def test_redemption_applies_the_links_initial_feature_flags(
        self, client, create_invite_link, clean_database
    ):
        link_id = create_invite_link(feature_flags=["hooks"])

        client.post(f"/invite/{link_id}/redeem", json={"email": "tester@example.com"})

        with clean_database.connection() as conn:
            account_id = store.account_id_for(conn, "tester@example.com")
            flags = store.feature_flags_for_account(conn, account_id=account_id)

        assert flags == ["hooks"]

    def test_the_grant_is_written_with_the_invite_link_as_its_reference(
        self, client, create_invite_link, clean_database
    ):
        link_id = create_invite_link(credit_grant_amount=17)

        client.post(f"/invite/{link_id}/redeem", json={"email": "tester@example.com"})

        with clean_database.connection() as conn:
            account_id = store.account_id_for(conn, "tester@example.com")
            [entry] = store.entries_for_account(conn, account_id=account_id)

        _id, kind, amount, actor, reference_type, reference_id, _note, _created_at = entry
        assert kind == "grant"
        assert amount == 17
        assert actor == "system:invite_link"
        assert reference_type == "invite_link"
        assert reference_id == link_id

    def test_redeeming_signs_in_an_existing_account_and_grants_again(
        self, client, create_invite_link, make_account, grant_credits
    ):
        account_id = make_account("existing@example.com")
        grant_credits(account_id, 5)
        link_id = create_invite_link(credit_grant_amount=10)

        response = client.post(
            f"/invite/{link_id}/redeem", json={"email": "existing@example.com"}
        )

        assert response.status_code == 200
        assert client.get("/auth/me").json()["email"] == "existing@example.com"
        assert client.get("/account").json()["balance"] == 15


class TestOneRedemptionPerAccountPerLink:
    def test_a_second_redemption_of_the_same_link_by_the_same_identity_is_refused(
        self, client, create_invite_link, clean_database
    ):
        link_id = create_invite_link(credit_grant_amount=10, max_uses=5)
        first = client.post(f"/invite/{link_id}/redeem", json={"email": "tester@example.com"})
        assert first.status_code == 200

        second = client.post(f"/invite/{link_id}/redeem", json={"email": "tester@example.com"})

        assert second.status_code != 200
        with clean_database.connection() as conn:
            account_id = store.account_id_for(conn, "tester@example.com")
            balance = store.balance_for_account(conn, account_id=account_id)
            entries = store.entries_for_account(conn, account_id=account_id)
        assert balance == 10
        assert len(entries) == 1

    def test_concurrent_redemptions_of_the_same_identity_grant_once(
        self, clean_database, create_invite_link, ports
    ):
        """AC3 under real concurrency: 20 threads race the same identity against the
        same link. The DB's UNIQUE(invite_link_id, identity_key) index — not an
        application-level lock — is what makes exactly one winner deterministic: unlike
        insert_credit_entry's below-zero guard (a read-then-decide numeric comparison
        that genuinely needs an advisory lock, per KAN-88's repair), this is a pure
        insert race with no read-decide window for two transactions to straddle — the
        index itself refuses the second row, whichever transaction commits second.
        """
        link_id = create_invite_link(credit_grant_amount=10, max_uses=20)
        identity_key = identity_key_for("racer@example.com")

        def attempt() -> bool:
            try:
                with clean_database.connection() as conn:
                    store.redeem_invite_link(
                        conn,
                        invite_link_id=link_id,
                        identity_key=identity_key,
                        now=ports.clock.now(),
                    )
                return True
            except InviteLinkUnusable:
                return False

        with ThreadPoolExecutor(max_workers=20) as pool:
            results = list(pool.map(lambda _: attempt(), range(20)))

        assert results.count(True) == 1


class TestMaxUsesAndExpiry:
    def test_stops_once_max_uses_is_reached(self, client, create_invite_link):
        link_id = create_invite_link(max_uses=1)
        first = client.post(f"/invite/{link_id}/redeem", json={"email": "first@example.com"})
        assert first.status_code == 200

        second = client.post(f"/invite/{link_id}/redeem", json={"email": "second@example.com"})
        assert second.status_code != 200

    def test_a_repeat_attempt_by_the_same_identity_does_not_consume_a_use_slot(
        self, client, create_invite_link, clean_database
    ):
        """Ordering proof: max_uses=2, one identity attempts three times. Only the first
        attempt succeeds (AC3); the two refused repeats must not eat into the two use
        slots, or one identity retrying could exhaust a link and starve every other
        tester — worse than anything the ACs ask for. A different, second identity
        still gets in."""
        link_id = create_invite_link(max_uses=2, credit_grant_amount=10)
        client.post(f"/invite/{link_id}/redeem", json={"email": "repeat@example.com"})
        client.post(f"/invite/{link_id}/redeem", json={"email": "repeat@example.com"})
        client.post(f"/invite/{link_id}/redeem", json={"email": "repeat@example.com"})

        other = client.post(f"/invite/{link_id}/redeem", json={"email": "other@example.com"})

        assert other.status_code == 200
        with clean_database.connection() as conn:
            row = conn.execute(
                "SELECT redemption_count FROM invite_link WHERE id = %s", (link_id,)
            ).fetchone()
        assert row[0] == 2

    def test_the_link_still_works_one_second_before_expiry(
        self, client, create_invite_link, clock
    ):
        expires_at = clock.now() + timedelta(seconds=10)
        link_id = create_invite_link(expires_at=expires_at)
        clock.advance(9)

        response = client.post(f"/invite/{link_id}/redeem", json={"email": "tester@example.com"})

        assert response.status_code == 200

    def test_the_link_stops_working_at_the_exact_expiry_instant(
        self, client, create_invite_link, clock
    ):
        expires_at = clock.now() + timedelta(seconds=10)
        link_id = create_invite_link(expires_at=expires_at)
        clock.advance(10)

        response = client.post(f"/invite/{link_id}/redeem", json={"email": "tester@example.com"})

        assert response.status_code != 200

    def test_concurrent_redemptions_by_different_identities_never_exceed_max_uses(
        self, clean_database, create_invite_link, ports
    ):
        """AC4 under real concurrency: 15 distinct identities race a link capped at 3
        uses. store.redeem_invite_link's UPDATE ... WHERE redemption_count < max_uses
        ... RETURNING mirrors redeem_magic_link_token's proven single-use guard — the
        row lock an UPDATE takes serialises concurrent claims, and Postgres re-evaluates
        the WHERE clause against the latest committed row once that lock releases, so
        two overlapping callers can never both push the count past the cap."""
        link_id = create_invite_link(max_uses=3, credit_grant_amount=5)
        identity_keys = [identity_key_for(f"racer{i}@example.com") for i in range(15)]

        def attempt(identity_key: str) -> bool:
            try:
                with clean_database.connection() as conn:
                    store.redeem_invite_link(
                        conn,
                        invite_link_id=link_id,
                        identity_key=identity_key,
                        now=ports.clock.now(),
                    )
                return True
            except InviteLinkUnusable:
                return False

        with ThreadPoolExecutor(max_workers=15) as pool:
            results = list(pool.map(attempt, identity_keys))

        assert results.count(True) == 3
        with clean_database.connection() as conn:
            row = conn.execute(
                "SELECT redemption_count FROM invite_link WHERE id = %s", (link_id,)
            ).fetchone()
        assert row[0] == 3


class TestIdentitySurvivesAccountDeletion:
    def test_delete_and_redeem_cannot_regrant(self, client, create_invite_link, clean_database):
        """AC5 by experiment, not assertion: redeem, tombstone the account (status flip
        + email scrub — this codebase's only buildable shape of "deletion", per the
        credit_entry append-only trigger blocking a real hard DELETE), then attempt to
        redeem the *same* link under the *same* email again, exactly as a delete-and-
        re-register loop would. It must be refused, and the ledger must gain nothing."""
        link_id = create_invite_link(credit_grant_amount=10, max_uses=10)
        email = "tester@example.com"

        first = client.post(f"/invite/{link_id}/redeem", json={"email": email})
        assert first.status_code == 200

        with clean_database.connection() as conn:
            account_id = store.account_id_for(conn, email)
            conn.execute(
                "UPDATE account SET status = 'tombstone', email = %s WHERE id = %s",
                (f"tombstoned-{account_id}@deleted.invalid", account_id),
            )
            # Sanity: the address really is free, as a real hard-delete's scrub would leave it.
            assert store.account_id_for(conn, email) is None

        second = client.post(f"/invite/{link_id}/redeem", json={"email": email})

        assert second.status_code != 200
        with clean_database.connection() as conn:
            assert store.account_id_for(conn, email) is None  # no new account got created
            balance = store.balance_for_account(conn, account_id=account_id)
            entries = store.entries_for_account(conn, account_id=account_id)
        assert balance == 10
        assert len(entries) == 1

    def test_the_identity_key_is_a_pure_function_of_the_email_alone(self):
        """Pins D10's actual mechanism, not just its outcome: the key never depends on
        any account row, so it is identical before and after tombstoning, email-
        scrubbing, or a brand-new account existing under the same address — that is what
        makes AC5 hold structurally rather than by accident of this test's ordering."""
        assert identity_key_for("Tester@Example.com ") == identity_key_for("tester@example.com")
        assert identity_key_for("tester@example.com") != identity_key_for("other@example.com")


class TestMultiLinkPrecedence:
    def test_a_second_different_link_adds_a_grant_and_overwrites_retention_and_flags(
        self, client, create_invite_link, clean_database
    ):
        """D13: Grants add (the ledger is append-only, nothing to decide); Retention
        Policy and Feature Flags are last-write-wins — the newest redemption's values
        replace the account's current ones outright, not merged with the first link's."""
        first_link = create_invite_link(
            credit_grant_amount=10,
            source_video_retention_days=7,
            clip_retention_days=7,
            feature_flags=["hooks"],
            max_uses=5,
        )
        second_link = create_invite_link(
            credit_grant_amount=20,
            source_video_retention_days=30,
            clip_retention_days=30,
            feature_flags=[],
            max_uses=5,
        )
        email = "tester@example.com"

        first = client.post(f"/invite/{first_link}/redeem", json={"email": email})
        second = client.post(f"/invite/{second_link}/redeem", json={"email": email})

        assert (first.status_code, second.status_code) == (200, 200)
        with clean_database.connection() as conn:
            account_id = store.account_id_for(conn, email)
            entries = store.entries_for_account(conn, account_id=account_id)
            flags = store.feature_flags_for_account(conn, account_id=account_id)

        assert sorted(entry[2] for entry in entries) == [10, 20]  # both Grants present
        account = client.get("/account").json()
        assert account["source_video_retention_days"] == 30  # second link's value wins
        assert account["clip_retention_days"] == 30
        assert flags == []  # replaced wholesale, not unioned with the first link's ["hooks"]


class TestConcurrentAccountCreationAcrossDifferentLinks:
    """KAN-90 repair cycle 1 (coordinator-reported): two *different* Invite Links,
    redeemed at the same instant by the same brand-new email, both used to see no
    account yet and both attempted to create one — one hit account.email's UNIQUE
    constraint and raised an uncaught UniqueViolation (measured: reproduces 6/6).
    Neither response may 500 either way this races; exactly one account and both
    Grants (D13: grants add) must exist afterward, regardless of which link's request
    happens to create the row and which finds it already there."""

    def test_two_different_links_redeemed_concurrently_by_the_same_new_email_both_succeed(
        self, client, second_client, create_invite_link, clean_database
    ):
        link_a = create_invite_link(credit_grant_amount=10, max_uses=5)
        link_b = create_invite_link(credit_grant_amount=20, max_uses=5)
        email = "racer@example.com"

        def redeem(test_client, link_id):
            return test_client.post(f"/invite/{link_id}/redeem", json={"email": email})

        with ThreadPoolExecutor(max_workers=2) as pool:
            future_a = pool.submit(redeem, client, link_a)
            future_b = pool.submit(redeem, second_client, link_b)
            response_a = future_a.result()
            response_b = future_b.result()

        assert response_a.status_code == 200
        assert response_b.status_code == 200
        with clean_database.connection() as conn:
            count = conn.execute(
                "SELECT COUNT(*) FROM account WHERE email = %s", (email,)
            ).fetchone()[0]
            account_id = store.account_id_for(conn, email)
            entries = store.entries_for_account(conn, account_id=account_id)

        assert count == 1  # never two rows for the same email
        assert sorted(entry[2] for entry in entries) == [10, 20]  # both Grants landed


class TestUnusableLinkGivesAPlainMessage:
    """AC6: unknown, exhausted or expired all give the same plain, non-500 message —
    collapsing the reasons into one response also avoids letting a caller distinguish
    "already used" from "never existed" (the same non-enumeration precedent
    /auth/magic-link already follows for account existence)."""

    def test_an_unknown_link_gives_a_plain_message_not_an_error_page(self, client):
        response = client.post(
            f"/invite/{uuid4()}/redeem", json={"email": "tester@example.com"}
        )

        assert response.status_code == 410
        assert response.json() == {"detail": "invite_link_unusable"}

    def test_a_malformed_link_id_gives_the_same_plain_message(self, client):
        response = client.post(
            "/invite/not-a-uuid/redeem", json={"email": "tester@example.com"}
        )

        assert response.status_code == 410
        assert response.json() == {"detail": "invite_link_unusable"}

    def test_an_expired_link_gives_the_same_plain_message(self, client, create_invite_link, clock):
        link_id = create_invite_link(expires_at=clock.now() + timedelta(seconds=1))
        clock.advance(1)

        response = client.post(f"/invite/{link_id}/redeem", json={"email": "tester@example.com"})

        assert response.status_code == 410
        assert response.json() == {"detail": "invite_link_unusable"}

    def test_an_exhausted_link_gives_the_same_plain_message(self, client, create_invite_link):
        link_id = create_invite_link(max_uses=1)
        client.post(f"/invite/{link_id}/redeem", json={"email": "first@example.com"})

        response = client.post(
            f"/invite/{link_id}/redeem", json={"email": "second@example.com"}
        )

        assert response.status_code == 410
        assert response.json() == {"detail": "invite_link_unusable"}

    def test_an_already_redeemed_link_gives_the_same_plain_message(
        self, client, create_invite_link
    ):
        link_id = create_invite_link(max_uses=5)
        client.post(f"/invite/{link_id}/redeem", json={"email": "tester@example.com"})

        response = client.post(
            f"/invite/{link_id}/redeem", json={"email": "tester@example.com"}
        )

        assert response.status_code == 410
        assert response.json() == {"detail": "invite_link_unusable"}
