from __future__ import annotations

import secrets
from typing import Any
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
from vidrezo.domain.jobs import JobKind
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

    Item 4/5 (repair cycle 2, binding user decision): a stranger who only knows an
    address and holds a live invite link must not be able to sign in as, or move
    grant/retention/flags onto, an account that already exists for that address — the
    entire magic-link architecture exists to prove the redeemer holds the mailbox, and
    redemption alone does not. `store.get_or_create_account`'s own atomic create signal
    (D16) is what decides the branch — never a prior SELECT, so the decision can't be
    raced. New email → apply everything and sign in here, one click (AC1's promise).
    Known email → the redemption is already claimed (D15: redeem_invite_link, above,
    is unchanged) but stays pending; a magic link is queued and grant/retention/flags
    complete only once it is followed (auth.py's /auth/session, Item 5 seam A) — no
    session is minted from this request. This does reintroduce the account-existence
    oracle /auth/magic-link deliberately avoids (signing in on one branch and not the
    other is observable); the user's chosen design accepts that here, and it is bounded
    by D15: probing burns a use slot per attempt.
    """
    now = ports.clock.now()
    session_ttl = config.setting("magic_link", "session_ttl_seconds")
    token_ttl = config.setting("magic_link", "token_ttl_seconds")
    identity_key = identity_key_for(request.email)

    try:
        link_uuid = UUID(invite_link_id)
    except ValueError:
        raise HTTPException(status_code=410, detail="invite_link_unusable") from None

    session_token: str | None = None
    mail_job: dict[str, Any] | None = None
    try:
        with pool.connection() as conn:
            link = store.redeem_invite_link(
                conn, invite_link_id=link_uuid, identity_key=identity_key, now=now
            )

            account_id, created = store.get_or_create_account(
                conn,
                email=request.email,
                source_video_retention_days=link.source_video_retention_days,
                clip_retention_days=link.clip_retention_days,
                now=now,
            )

            if created:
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
                store.mark_redemption_applied(
                    conn, invite_link_id=link.id, identity_key=identity_key, now=now
                )
                session_token = secrets.token_urlsafe(32)
                store.insert_session(
                    conn,
                    account_id=account_id,
                    token=session_token,
                    expires_at=magic_link.expiry(now, session_ttl),
                    now=now,
                )
            else:
                token = secrets.token_urlsafe(32)
                token_id = store.insert_magic_link_token(
                    conn,
                    email=request.email,
                    token=token,
                    expires_at=magic_link.expiry(now, token_ttl),
                    now=now,
                )
                job_id = store.insert_job(
                    conn,
                    kind=JobKind.MAIL,
                    payload={"email": request.email, "token_id": str(token_id)},
                    reference_type="magic_link_token",
                    reference_id=token_id,
                    now=now,
                )
                # Reuses mail.magic_link's existing copy (has_account=True) rather than
                # adding a third mail variant — see handle_mail/send_sign_in_mail, whose
                # has_account is a plain bool shared with /auth/magic-link.
                mail_job = {
                    "job_id": str(job_id),
                    "kind": str(JobKind.MAIL),
                    "email": request.email,
                    "token": token,
                    "has_account": True,
                }
    except InviteLinkUnusable:
        raise HTTPException(status_code=410, detail="invite_link_unusable") from None

    if mail_job is not None:
        # Queued after commit, same as /auth/magic-link: the token itself rides the
        # queue message and is never persisted, only its hash is.
        ports.queue.enqueue(mail_job)
        response.status_code = 202
        return {"status": "check_email"}

    response.set_cookie(
        SESSION_COOKIE,
        session_token,
        max_age=session_ttl,
        httponly=True,
        secure=config.setting("web", "session_cookie_secure"),
        samesite="lax",
        path="/",
    )
    return {"email": request.email}
