from __future__ import annotations

from uuid import UUID

from fastapi import Depends, HTTPException, Request
from psycopg_pool import ConnectionPool

from vidrezo.api import store
from vidrezo.config import Config
from vidrezo.ports import Ports

SESSION_COOKIE = "vidrezo_session"


def get_pool(request: Request) -> ConnectionPool:
    return request.app.state.pool


def get_ports(request: Request) -> Ports:
    return request.app.state.ports


def get_config(request: Request) -> Config:
    return request.app.state.config


def get_current_account(
    request: Request,
    pool: ConnectionPool = Depends(get_pool),
    ports: Ports = Depends(get_ports),
) -> tuple[UUID, str]:
    """The signed-in (account_id, email), resolved from the session cookie.

    Modelled on the inline check `/auth/me` used before this was extracted.
    """
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise HTTPException(status_code=401, detail="not_signed_in")

    with pool.connection() as conn:
        account = store.account_for_session(conn, token=token, now=ports.clock.now())
    if account is None:
        raise HTTPException(status_code=401, detail="not_signed_in")
    return account


def get_current_admin(
    account: tuple[UUID, str] = Depends(get_current_account),
    pool: ConnectionPool = Depends(get_pool),
    config: Config = Depends(get_config),
) -> UUID:
    """The signed-in admin's account id. A creator gets 403: signed in, not allowed."""
    account_id, _email = account
    with pool.connection() as conn:
        admin = store.is_admin(conn, account_id=account_id)
    if not admin:
        raise HTTPException(status_code=403, detail=config.public["copy"]["admin"]["not_admin"])
    return account_id


def admin_actor(account_id: UUID) -> str:
    """The ledger actor for everything the admin panel writes (ADR 0001)."""
    return f"admin:{account_id}"
