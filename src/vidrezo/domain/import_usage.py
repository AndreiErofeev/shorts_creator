"""The per-account monthly raw-GB import cap (AC6) — pure rules, no I/O."""

from __future__ import annotations

from datetime import datetime


def month_bounds(now: datetime) -> tuple[datetime, datetime]:
    """[start, end) of the calendar month `now` falls in, in `now`'s own timezone."""
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if start.month == 12:
        end = start.replace(year=start.year + 1, month=1)
    else:
        end = start.replace(month=start.month + 1)
    return start, end


def exceeds_monthly_cap(*, used_bytes: int, cap_bytes: int) -> bool:
    return used_bytes >= cap_bytes
