from __future__ import annotations

import secrets
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field, field_validator

from vidrezo.api import store
from vidrezo.api.deps import SESSION_COOKIE, get_config, get_current_account, get_pool, get_ports
from vidrezo.config import Config
from vidrezo.domain import email as email_rules
from vidrezo.domain import magic_link
from vidrezo.domain.invite_link import INVITE_LINK_REFERENCE_TYPE, identity_key_for
from vidrezo.domain.jobs import JobKind
from vidrezo.ports import Ports

router = APIRouter(prefix="/auth")


class MagicLinkRequest(BaseModel):
    email: str = Field(max_length=320)  # RFC 5321's longest deliverable address

    @field_validator("email")
    @classmethod
    def must_be_an_address(cls, value: str) -> str:
        if not email_rules.is_address(value):
            raise ValueError("not an email address")
        return email_rules.normalise(value)


@router.post("/magic-link", status_code=202)
def request_magic_link(
    request: MagicLinkRequest,
    response: Response,
    pool: ConnectionPool = Depends(get_pool),
    ports: Ports = Depends(get_ports),
    config: Config = Depends(get_config),
) -> dict[str, str]:
    now = ports.clock.now()
    token = secrets.token_urlsafe(32)
    ttl = config.setting("magic_link", "token_ttl_seconds")

    with pool.connection() as conn:
        account_id = store.account_id_for(conn, request.email)
        token_id = store.insert_magic_link_token(
            conn,
            email=request.email,
            token=token,
            expires_at=magic_link.expiry(now, ttl),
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

    # The token itself rides the queue and is never persisted: the row keeps only its hash.
    ports.queue.enqueue(
        {
            "job_id": str(job_id),
            "kind": str(JobKind.MAIL),
            "email": request.email,
            "token": token,
            "has_account": account_id is not None,
        }
    )
    return {"status": "accepted"}


class SessionRequest(BaseModel):
    token: str


@router.post("/session")
def redeem_magic_link(
    request: SessionRequest,
    response: Response,
    pool: ConnectionPool = Depends(get_pool),
    ports: Ports = Depends(get_ports),
    config: Config = Depends(get_config),
) -> dict[str, str]:
    now = ports.clock.now()
    ttl = config.setting("magic_link", "session_ttl_seconds")

    # Raising inside the transaction would roll the redemption back and hand the
    # token a second life, so the refusal is decided here and raised after commit.
    session_token = secrets.token_urlsafe(32)
    with pool.connection() as conn:
        email = store.redeem_magic_link_token(conn, token=request.token, now=now)
        # Invite-only for the tester phase: signing in never creates an account.
        account_id = store.account_id_for(conn, email) if email else None
        if account_id is not None:
            store.insert_session(
                conn,
                account_id=account_id,
                token=session_token,
                expires_at=magic_link.expiry(now, ttl),
                now=now,
            )
            # Item 5, seam A (KAN-90 repair cycle 2): complete any Invite Link
            # redemption(s) left pending because they targeted this address while it
            # already had an account (Item 4's takeover fix, invite.py) — grant,
            # Retention Policy and Feature Flags land now, for the first time, only
            # because this magic link proves the redeemer holds the mailbox. The claim
            # is atomic (store.claim_pending_redemptions) and, when several are pending
            # at once, applies them in created_at order so D13's last-write-wins holds
            # the same as the immediate path.
            identity_key = identity_key_for(email)
            for redemption in store.claim_pending_redemptions(
                conn, identity_key=identity_key, now=now
            ):
                store.apply_retention(
                    conn,
                    account_id=account_id,
                    source_video_retention_days=redemption.source_video_retention_days,
                    clip_retention_days=redemption.clip_retention_days,
                )
                store.replace_feature_flags(
                    conn,
                    account_id=account_id,
                    names=redemption.feature_flags,
                    now=now,
                )
                store.grant_credits(
                    conn,
                    account_id=account_id,
                    amount=redemption.credit_grant_amount,
                    actor="system:invite_link",
                    reference_type=INVITE_LINK_REFERENCE_TYPE,
                    reference_id=redemption.invite_link_id,
                    note="Invite Link redemption",
                    now=now,
                    config=config,
                )

    if account_id is None:
        raise HTTPException(status_code=401, detail="link_not_usable")

    response.set_cookie(
        SESSION_COOKIE,
        session_token,
        max_age=ttl,
        httponly=True,
        secure=config.setting("web", "session_cookie_secure"),
        samesite="lax",
        path="/",
    )
    return {"email": email}


@router.get("/me")
def read_signed_in_account(
    account: tuple[UUID, str] = Depends(get_current_account),
) -> dict[str, str]:
    account_id, email = account
    return {"account_id": str(account_id), "email": email}
