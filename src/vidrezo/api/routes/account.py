from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from psycopg_pool import ConnectionPool

from vidrezo.api import store
from vidrezo.api.deps import get_current_account, get_pool

router = APIRouter(prefix="/account")


@router.get("")
def read_account(
    account: tuple[UUID, str] = Depends(get_current_account),
    pool: ConnectionPool = Depends(get_pool),
) -> dict[str, int]:
    account_id, _email = account
    with pool.connection() as conn:
        balance = store.balance_for_account(conn, account_id=account_id)
        retention = store.retention_for_account(conn, account_id=account_id)
    if retention is None:
        # The session outlived the account row (e.g. deleted between the two
        # lookups) — treat it the same as any other no-longer-valid session.
        raise HTTPException(status_code=401, detail="not_signed_in")
    source_video_days, clip_days = retention
    return {
        "balance": balance,
        "source_video_retention_days": source_video_days,
        "clip_retention_days": clip_days,
    }
