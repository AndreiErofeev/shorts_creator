from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field, field_validator

from vidrezo.api import store
from vidrezo.api.deps import get_config, get_pool, get_ports
from vidrezo.config import Config
from vidrezo.domain import email as email_rules
from vidrezo.domain import magic_link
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


SESSION_COOKIE = "vidrezo_session"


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
    request: Request,
    pool: ConnectionPool = Depends(get_pool),
    ports: Ports = Depends(get_ports),
) -> dict[str, str]:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise HTTPException(status_code=401, detail="not_signed_in")

    with pool.connection() as conn:
        account = store.account_for_session(conn, token=token, now=ports.clock.now())
    if account is None:
        raise HTTPException(status_code=401, detail="not_signed_in")

    account_id, email = account
    return {"account_id": str(account_id), "email": email}
