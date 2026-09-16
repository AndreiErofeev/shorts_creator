from __future__ import annotations

from datetime import datetime, timedelta


def expiry(now: datetime, ttl_seconds: int) -> datetime:
    return now + timedelta(seconds=ttl_seconds)


def is_redeemable(*, expires_at: datetime, redeemed_at: datetime | None, now: datetime) -> bool:
    return redeemed_at is None and now < expires_at
