from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import uuid4

import pytest

from vidrezo.api import store
from vidrezo.domain.invite_link import InviteLinkUnusable, identity_key_for


class TestInviteLinkCreation:
    def test_creates_a_link_with_a_positive_grant(self, clean_database, ports, config):
        with clean_database.connection() as conn:
            link_id = store.create_invite_link(
                conn,
                config=config,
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
    def test_refuses_a_non_positive_grant_amount(self, clean_database, ports, config, amount):
        """D12: closes the below-zero refusal path at its source, so a Grant's amount
        is never negative by the time it could reach the ledger through redemption."""
        with clean_database.connection() as conn, pytest.raises(ValueError):
            store.create_invite_link(
                conn,
                config=config,
                credit_grant_amount=amount,
                source_video_retention_days=14,
                clip_retention_days=14,
                feature_flags=[],
                max_uses=1,
                expires_at=ports.clock.now() + timedelta(days=30),
                now=ports.clock.now(),
            )

    def test_refuses_a_non_positive_max_uses(self, clean_database, ports, config):
        with clean_database.connection() as conn, pytest.raises(ValueError):
            store.create_invite_link(
                conn,
                config=config,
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

    # test_redeeming_signs_in_an_existing_account_and_grants_again used to live here,
    # pinning immediate sign-in + immediate grant for a *known* email. KAN-90 repair
    # cycle 2, Item 4 (binding user decision) makes that exact case a takeover: it is
    # superseded by TestKnownEmailRedemptionStaysPendingUntilMailboxIsProven and
    # TestPendingRedemptionCompletesOnceTheMagicLinkIsFollowed below.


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


class TestPlusAddressingCannotFarmALink:
    """Item 1 [BLOCKER, R3]: one mailbox must not redeem the same link repeatedly by
    cycling `+tag` sub-addresses — the ticket's own stated threat ("a leaked link must
    not be farmable"). Case and whitespace already fold via domain/email.normalise;
    this pins the sub-addressing fold specifically (identity_key_for, not normalise —
    see its docstring for why that split matters)."""

    def test_five_sub_addresses_of_one_mailbox_collide_on_one_identity(self):
        base = identity_key_for("farmer@example.com")
        assert identity_key_for("farmer+a@example.com") == base
        assert identity_key_for("farmer+b@example.com") == base
        assert identity_key_for("FARMER+c@Example.com") == base
        assert identity_key_for(" farmer+d@example.com ") == base

    def test_only_the_first_sub_address_of_a_link_can_redeem_it(
        self, client, create_invite_link, clean_database
    ):
        link_id = create_invite_link(credit_grant_amount=10, max_uses=10)

        first = client.post(f"/invite/{link_id}/redeem", json={"email": "farmer@example.com"})
        second = client.post(f"/invite/{link_id}/redeem", json={"email": "farmer+a@example.com"})
        third = client.post(
            f"/invite/{link_id}/redeem", json={"email": "FARMER+b@Example.com"}
        )

        assert first.status_code == 200
        assert second.status_code != 200
        assert third.status_code != 200
        with clean_database.connection() as conn:
            row = conn.execute(
                "SELECT redemption_count FROM invite_link WHERE id = %s", (link_id,)
            ).fetchone()
            account_id = store.account_id_for(conn, "farmer@example.com")
            entries = store.entries_for_account(conn, account_id=account_id)
        assert row[0] == 1  # neither repeat consumed a use slot (same as any repeat identity)
        assert len(entries) == 1  # exactly one grant, not five

    def test_dots_in_the_local_part_are_not_folded(self):
        """Only Gmail ignores dots; folding them for every provider would collide
        genuinely different people elsewhere into one identity — Item 1's second trap."""
        assert identity_key_for("first.last@example.com") != identity_key_for(
            "firstlast@example.com"
        )


class TestIdentityKeyNeverStoresTheRawAddress:
    """Item 3 [SHOULD-FIX, R2]: pins D10's core rationale — a mutated identity_key_for
    that returned the raw address with no hashing passed 25/25 before this. Assert the
    stored value's *shape and non-disclosure*, not a hardcoded digest of one address:
    a hardcoded expected digest would have to be recomputed by hand every time Item 1's
    folding rule changes what gets hashed, which is exactly the kind of test that breaks
    for the wrong reason."""

    def test_the_stored_identity_key_is_a_sha256_digest_that_does_not_contain_the_address(
        self, client, create_invite_link, clean_database
    ):
        link_id = create_invite_link()
        email = "tester@example.com"

        client.post(f"/invite/{link_id}/redeem", json={"email": email})

        with clean_database.connection() as conn:
            row = conn.execute(
                "SELECT identity_key FROM invite_redemption WHERE invite_link_id = %s",
                (link_id,),
            ).fetchone()
        stored = row[0]
        assert re.fullmatch(r"[0-9a-f]{64}", stored)  # a SHA-256 hex digest, nothing else
        assert email not in stored
        assert email.lower() not in stored.lower()
        assert "tester" not in stored
        assert "example.com" not in stored


class TestMultiLinkPrecedence:
    def test_a_second_different_link_completes_pending_adds_a_grant_and_overwrites_retention(
        self, client, create_invite_link, clean_database, mailer, drain
    ):
        """D13: Grants add (the ledger is append-only, nothing to decide); Retention
        Policy and Feature Flags are last-write-wins — the newest redemption's values
        replace the account's current ones outright, not merged with the first link's.
        Since KAN-90 repair cycle 2 (Item 4/5), the second redemption targets an email
        that now has an account (the first redemption just created it), so it stays
        pending until the emailed magic link is followed — D13 is proven once that
        completion runs, not at the second redeem call itself."""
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

        assert first.status_code == 200
        assert second.status_code == 202  # pending — the email already has an account now
        drain()
        token = mailer.only().body.split("?token=")[1].split()[0]
        client.post("/auth/session", json={"token": token})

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

    What this test protects (coordinator's repair cycle 3 ruling, restated in
    substance rather than the response codes it happened to produce at the time): no
    uncaught 500 from either request, exactly one account row for the email, and both
    Grants eventually land (D13: grants add) — regardless of which link's request
    creates the row and which finds it already there.

    Repair cycle 2's Item 4 (binding user decision) changed what "finds it already
    there" means for the loser of this exact race. D16 branches new-vs-known on
    get_or_create_account's own atomic create signal, so the loser — who genuinely
    just lost an in-flight race to create this account, not found a pre-existing one —
    is indistinguishable from an ordinary known-email redemption and is routed into
    Item 4/5's pending path: one request signs in immediately (200), the other's Grant
    is recorded pending and lands only once its own magic link is followed (202, then
    a second request to /auth/session). The two response codes are asymmetric on
    purpose now; what must never regress is the substance above, not the old 200/200
    shape."""

    def test_two_different_links_redeemed_concurrently_by_the_same_new_email_both_succeed(
        self, client, second_client, create_invite_link, mailer, drain, clean_database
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

        # Repair cycle 1's actual guarantee: never an uncaught UniqueViolation 500 on
        # either side of the race, whichever request loses it.
        assert response_a.status_code != 500
        assert response_b.status_code != 500
        # One request wins the create race and signs in immediately; the other loses
        # it and is treated as a known-email redemption (Item 4) — pending, not 500.
        assert sorted([response_a.status_code, response_b.status_code]) == [200, 202]

        with clean_database.connection() as conn:
            count = conn.execute(
                "SELECT COUNT(*) FROM account WHERE email = %s", (email,)
            ).fetchone()[0]
        assert count == 1  # never two rows for the same email

        # The loser's Grant completes once its magic link is followed (Item 5).
        drain()
        token = mailer.only().body.split("?token=")[1].split()[0]
        client.post("/auth/session", json={"token": token})

        with clean_database.connection() as conn:
            account_id = store.account_id_for(conn, email)
            entries = store.entries_for_account(conn, account_id=account_id)
        assert sorted(entry[2] for entry in entries) == [10, 20]  # both Grants landed


class TestUnusableLinkGivesAPlainMessage:
    """AC6: unknown, exhausted or expired all give the same plain, non-500 message —
    collapsing the reasons into one response also avoids letting a caller distinguish
    "already used" from "never existed" (the same non-enumeration precedent
    /auth/magic-link already follows for account existence)."""

    def test_an_unknown_link_gives_a_plain_message_not_an_error_page(self, client, clean_database):
        response = client.post(
            f"/invite/{uuid4()}/redeem", json={"email": "tester@example.com"}
        )

        assert response.status_code == 410
        assert response.json() == {"detail": "invite_link_unusable"}
        with clean_database.connection() as conn:
            assert store.account_id_for(conn, "tester@example.com") is None
            assert conn.execute("SELECT COUNT(*) FROM credit_entry").fetchone()[0] == 0

    def test_a_malformed_link_id_gives_the_same_plain_message(self, client, clean_database):
        response = client.post(
            "/invite/not-a-uuid/redeem", json={"email": "tester@example.com"}
        )

        assert response.status_code == 410
        assert response.json() == {"detail": "invite_link_unusable"}
        with clean_database.connection() as conn:
            assert store.account_id_for(conn, "tester@example.com") is None
            assert conn.execute("SELECT COUNT(*) FROM credit_entry").fetchone()[0] == 0

    def test_an_expired_link_gives_the_same_plain_message(
        self, client, create_invite_link, clock, clean_database
    ):
        link_id = create_invite_link(expires_at=clock.now() + timedelta(seconds=1))
        clock.advance(1)

        response = client.post(f"/invite/{link_id}/redeem", json={"email": "tester@example.com"})

        assert response.status_code == 410
        assert response.json() == {"detail": "invite_link_unusable"}
        with clean_database.connection() as conn:
            assert store.account_id_for(conn, "tester@example.com") is None
            assert conn.execute("SELECT COUNT(*) FROM credit_entry").fetchone()[0] == 0

    def test_an_exhausted_link_gives_the_same_plain_message(
        self, client, create_invite_link, clean_database
    ):
        """Item 2 [BLOCKER, R2]: AC4's "grants nothing" was never asserted here — a
        mutation leaking one credit on this path sailed through 25/25. Pin balance,
        ledger and account state for the refused identity, not just the response body."""
        link_id = create_invite_link(max_uses=1)
        client.post(f"/invite/{link_id}/redeem", json={"email": "first@example.com"})

        response = client.post(
            f"/invite/{link_id}/redeem", json={"email": "second@example.com"}
        )

        assert response.status_code == 410
        assert response.json() == {"detail": "invite_link_unusable"}
        with clean_database.connection() as conn:
            assert store.account_id_for(conn, "second@example.com") is None
            first_account_id = store.account_id_for(conn, "first@example.com")
            entries = store.entries_for_account(conn, account_id=first_account_id)
        assert len(entries) == 1  # only first@example.com's own grant — nothing leaked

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


class TestKnownEmailRedemptionStaysPendingUntilMailboxIsProven:
    """Item 4 (binding user decision) + Item 6 (R3 should-fix, closed by Item 5): R3
    accepted "sign the redeemer in as the victim" as product behaviour by deferring to
    AC1's wording; that was wrong — AC1 says redemption signs in an *existing* account,
    not that it does so without proving the redeemer holds that address's mailbox. A
    stranger with only a victim's address and any live invite link must not be able to
    sign in as the victim, nor move the link's grant/retention/flags onto the victim's
    account, without the redeemer following an emailed magic link first."""

    def test_redemption_against_a_known_email_mints_no_session_and_changes_nothing_yet(
        self, client, create_invite_link, make_account, grant_credits, clean_database, ports
    ):
        account_id = make_account("existing@example.com")
        grant_credits(account_id, 5)
        with clean_database.connection() as conn:
            store.replace_feature_flags(
                conn, account_id=account_id, names=["hooks"], now=ports.clock.now()
            )
        link_id = create_invite_link(
            credit_grant_amount=10,
            source_video_retention_days=1,
            clip_retention_days=1,
            feature_flags=[],
        )

        response = client.post(
            f"/invite/{link_id}/redeem", json={"email": "existing@example.com"}
        )

        assert response.status_code == 202
        assert response.json() == {"status": "check_email"}
        assert client.get("/auth/me").status_code == 401  # no session minted for a stranger

        with clean_database.connection() as conn:
            balance = store.balance_for_account(conn, account_id=account_id)
            retention = store.retention_for_account(conn, account_id=account_id)
            flags = store.feature_flags_for_account(conn, account_id=account_id)
        assert balance == 5  # the link's 10 credits have not landed
        assert retention == (7, 7)  # make_account's default, not the link's (1, 1)
        assert flags == ["hooks"]  # not replaced with the link's []

    def test_redemption_against_a_known_email_still_claims_the_use_slot_and_the_identity(
        self, client, create_invite_link, make_account, clean_database
    ):
        """D15: the pending path does not change redeem_invite_link — the identity claim
        and redemption_count increment still happen at redemption time, before the
        new-vs-known branch, same as every other redemption."""
        make_account("existing@example.com")
        link_id = create_invite_link(max_uses=5)

        client.post(f"/invite/{link_id}/redeem", json={"email": "existing@example.com"})

        with clean_database.connection() as conn:
            row = conn.execute(
                "SELECT redemption_count FROM invite_link WHERE id = %s", (link_id,)
            ).fetchone()
            repeat = client.post(
                f"/invite/{link_id}/redeem", json={"email": "existing@example.com"}
            )
        assert row[0] == 1
        assert repeat.status_code == 410  # same identity, refused same as any repeat


class TestPendingRedemptionCompletesOnceTheMagicLinkIsFollowed:
    """Item 5, seam A: grant/Retention Policy/Feature Flags land only once the emailed
    magic link proves the redeemer holds the address's mailbox — completion happens
    inside POST /auth/session (see store.claim_pending_redemptions)."""

    def test_following_the_link_signs_in_and_applies_the_grant_retention_and_flags(
        self, client, create_invite_link, make_account, grant_credits, mailer, drain, clean_database
    ):
        account_id = make_account("existing@example.com")
        grant_credits(account_id, 5)
        link_id = create_invite_link(
            credit_grant_amount=10,
            source_video_retention_days=21,
            clip_retention_days=3,
            feature_flags=["hooks"],
        )
        client.post(f"/invite/{link_id}/redeem", json={"email": "existing@example.com"})
        drain()
        token = mailer.only().body.split("?token=")[1].split()[0]

        session = client.post("/auth/session", json={"token": token})

        assert session.status_code == 200
        assert client.get("/auth/me").json()["email"] == "existing@example.com"
        with clean_database.connection() as conn:
            balance = store.balance_for_account(conn, account_id=account_id)
            retention = store.retention_for_account(conn, account_id=account_id)
            flags = store.feature_flags_for_account(conn, account_id=account_id)
        assert balance == 15  # 5 pre-existing + the link's 10
        assert retention == (21, 3)
        assert flags == ["hooks"]

    def test_a_second_click_of_the_same_link_grants_nothing_further(
        self, client, create_invite_link, make_account, mailer, drain, clean_database
    ):
        """The completion claim is `WHERE applied_at IS NULL` — once claimed, a
        redemption cannot be re-applied by revisiting an old (already-redeemed) magic
        link for the same address."""
        account_id = make_account("existing@example.com")
        link_id = create_invite_link(credit_grant_amount=10)
        client.post(f"/invite/{link_id}/redeem", json={"email": "existing@example.com"})
        drain()
        token = mailer.only().body.split("?token=")[1].split()[0]
        client.post("/auth/session", json={"token": token})

        client.post("/auth/magic-link", json={"email": "existing@example.com"})
        drain()
        second_token = mailer.sent[-1].body.split("?token=")[1].split()[0]
        client.post("/auth/session", json={"token": second_token})

        with clean_database.connection() as conn:
            entries = store.entries_for_account(conn, account_id=account_id)
        assert len(entries) == 1  # not re-granted on an ordinary later sign-in

    def test_two_concurrent_completions_never_double_grant(
        self, client, second_client, create_invite_link, make_account, mailer, drain, clean_database
    ):
        """Requirement 1: the completion claim is `UPDATE ... WHERE applied_at IS NULL`,
        never SELECT-then-grant, so two concurrent magic-link redemptions racing the
        same identity's pending set can never both apply the same redemption."""
        account_id = make_account("existing@example.com")
        link_a = create_invite_link(credit_grant_amount=40)
        link_b = create_invite_link(credit_grant_amount=15)
        client.post(f"/invite/{link_a}/redeem", json={"email": "existing@example.com"})
        client.post(f"/invite/{link_b}/redeem", json={"email": "existing@example.com"})
        drain()
        tokens = [mail.body.split("?token=")[1].split()[0] for mail in mailer.sent]
        assert len(tokens) == 2

        def redeem(test_client, token):
            return test_client.post("/auth/session", json={"token": token})

        with ThreadPoolExecutor(max_workers=2) as pool:
            future_a = pool.submit(redeem, client, tokens[0])
            future_b = pool.submit(redeem, second_client, tokens[1])
            response_a = future_a.result()
            response_b = future_b.result()

        assert response_a.status_code == 200
        assert response_b.status_code == 200
        with clean_database.connection() as conn:
            entries = store.entries_for_account(conn, account_id=account_id)
        assert sorted(entry[2] for entry in entries) == [15, 40]  # both grants, exactly once each

    def test_several_pending_redemptions_apply_together_in_created_at_order(
        self, client, create_invite_link, make_account, mailer, drain, clean_database, clock
    ):
        """Requirement 2 (D13 at completion time): Grants add regardless of order;
        Retention Policy and Feature Flags are last-write-wins in created_at order — the
        same semantics TestMultiLinkPrecedence proves for the immediate path. Two
        pending redemptions accumulate here (both against an already-known email)
        before either is completed, so one magic-link click must apply both, in order."""
        account_id = make_account("existing@example.com")
        link_a = create_invite_link(
            credit_grant_amount=10,
            source_video_retention_days=7,
            clip_retention_days=7,
            feature_flags=["hooks"],
        )
        link_b = create_invite_link(
            credit_grant_amount=20,
            source_video_retention_days=30,
            clip_retention_days=30,
            feature_flags=[],
        )
        client.post(f"/invite/{link_a}/redeem", json={"email": "existing@example.com"})
        clock.advance(1)  # distinct created_at so ordering is provable, not accidental
        client.post(f"/invite/{link_b}/redeem", json={"email": "existing@example.com"})
        drain()
        token = mailer.sent[0].body.split("?token=")[1].split()[0]

        client.post("/auth/session", json={"token": token})

        with clean_database.connection() as conn:
            entries = store.entries_for_account(conn, account_id=account_id)
            retention = store.retention_for_account(conn, account_id=account_id)
            flags = store.feature_flags_for_account(conn, account_id=account_id)
        assert sorted(entry[2] for entry in entries) == [10, 20]  # both grants landed
        assert retention == (30, 30)  # link_b's, redeemed later — last write wins
        assert flags == []  # link_b's flags replace link_a's ["hooks"] wholesale
