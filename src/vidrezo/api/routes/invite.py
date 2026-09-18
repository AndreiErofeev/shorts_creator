from __future__ import annotations

import secrets
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field, field_validator

from vidrezo.api import store
from vidrezo.api.deps import SESSION_COOKIE, get_config, get_pool, get_ports
from vidrezo.config import Config
from vidrezo.domain import email as email_rules
from vidrezo.domain import magic_link
from vidrezo.domain.invite_link import (
    INVITE_LINK_REFERENCE_TYPE,
    InviteLinkUnusable,
    identity_key_for,
)
from vidrezo.ports import Ports

router = APIRouter(prefix="/invite")


class InviteRedemptionRequest(BaseModel):
    email: str = Field(max_length=320)

    @field_validator("email")
    @classmethod
    def must_be_an_address(cls, value: str) -> str:
        if not email_rules.is_address(value):
            raise ValueError("not an email address")
        return email_rules.normalise(value)


@router.post("/{invite_link_id}/redeem")
def redeem_invite_link(
    invite_link_id: str,
    request: InviteRedemptionRequest,
    response: Response,
    pool: ConnectionPool = Depends(get_pool),
    ports: Ports = Depends(get_ports),
    config: Config = Depends(get_config),
) -> dict[str, str]:
    """AC1/AC2: sign in an existing account or create one, apply the link's Retention
    Policy and initial Feature Flags (D13: last-write-wins), and grant credit through
    the ledger with the Invite Link as its reference. AC3/AC4/AC5 are enforced entirely
    inside store.redeem_invite_link before any account is touched — a repeat identity or
    an exhausted/expired link never reaches account creation or the ledger.

    A path segment that is not even a UUID is treated the same as one that is a UUID but
    matches no row: both are AC6's "unknown link" (see InviteLinkUnusable handling
    below) rather than a validation-shaped 422 that would leak which malformed inputs
    are and are not real links.
    """
    now = ports.clock.now()
    ttl = config.setting("magic_link", "session_ttl_seconds")
    identity_key = identity_key_for(request.email)

    try:
        link_uuid = UUID(invite_link_id)
    except ValueError:
        raise HTTPException(status_code=410, detail="invite_link_unusable") from None

    session_token = secrets.token_urlsafe(32)
    try:
        with pool.connection() as conn:
            link = store.redeem_invite_link(
                conn, invite_link_id=link_uuid, identity_key=identity_key, now=now
            )

            # get_or_create_account is race-safe (KAN-90 repair cycle 1) for the case
            # where two different links, redeemed concurrently for the same brand-new
            # email, would otherwise both attempt to create the same account. Retention
            # and Feature Flags are applied unconditionally afterward — D13's
            # last-write-wins applies the same whether this call created the row,
            # found it already there, or found it because a concurrent redemption on
            # another link just won the race to create it.
            account_id = store.get_or_create_account(
                conn,
                email=request.email,
                source_video_retention_days=link.source_video_retention_days,
                clip_retention_days=link.clip_retention_days,
                now=now,
            )
            store.apply_retention(
                conn,
                account_id=account_id,
                source_video_retention_days=link.source_video_retention_days,
                clip_retention_days=link.clip_retention_days,
            )
            store.replace_feature_flags(
                conn, account_id=account_id, names=link.feature_flags, now=now
            )
            store.grant_credits(
                conn,
                account_id=account_id,
                amount=link.credit_grant_amount,
                actor="system:invite_link",
                reference_type=INVITE_LINK_REFERENCE_TYPE,
                reference_id=link.id,
                note="Invite Link redemption",
                now=now,
                config=config,
            )
            store.insert_session(
                conn,
                account_id=account_id,
                token=session_token,
                expires_at=magic_link.expiry(now, ttl),
                now=now,
            )
    except InviteLinkUnusable:
        raise HTTPException(status_code=410, detail="invite_link_unusable") from None

    response.set_cookie(
        SESSION_COOKIE,
        session_token,
        max_age=ttl,
        httponly=True,
        secure=config.setting("web", "session_cookie_secure"),
        samesite="lax",
        path="/",
    )
    return {"email": request.email}
