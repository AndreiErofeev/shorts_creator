from __future__ import annotations

from enum import StrEnum


class CreditEntryKind(StrEnum):
    CHARGE = "charge"
    REFUND = "refund"
    GRANT = "grant"
    ADJUSTMENT = "adjustment"


class BalanceWouldGoNegative(Exception):
    """Raised when an Adjustment's signed amount would take a balance below zero.

    The message is a caller-supplied, user-visible string — per house rule it lives
    in defaults.toml (`server.credit_ledger.adjustment_below_zero_message`), not here.
    """


def would_go_negative(*, current_balance: int, amount: int) -> bool:
    """The rule an Adjustment is refused, not clamped, against."""
    return current_balance + amount < 0
