from __future__ import annotations

import hashlib

from vidrezo.domain import email as email_rules

# ADR 0001 names the domain term "Invite Link" as one of the three reference kinds a
# ledger entry can carry; this is the literal, matching the table name too (KAN-90).
INVITE_LINK_REFERENCE_TYPE = "invite_link"


def identity_key_for(email: str) -> str:
    """AC5's redemption identity key: SHA-256 hex digest of the normalised email (D10).

    Deliberately independent of any account row's id, so it survives that row being
    tombstoned (or, if a future ticket adds one, hard-deleted): the same email always
    hashes to the same key, whatever account currently holds — or once held — it.
    Precedented: this codebase already hashes magic-link tokens at rest the same way
    (api/store.py's hash_token) rather than keeping the raw value.
    """
    return hashlib.sha256(email_rules.normalise(email).encode()).hexdigest()


class InviteLinkUnusable(Exception):
    """Base for every reason redemption refuses a link — unknown, exhausted, expired,
    or already redeemed by this identity. AC6 asks for one plain message covering all
    of these, not a distinction that could let a caller enumerate valid links or probe
    which addresses have already redeemed one; routes should catch this base class
    alone and never leak which subtype fired.
    """


class UnknownInviteLink(InviteLinkUnusable):
    pass


class InviteLinkAlreadyRedeemed(InviteLinkUnusable):
    pass


class InviteLinkExhaustedOrExpired(InviteLinkUnusable):
    pass
