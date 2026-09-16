from __future__ import annotations

from enum import StrEnum


class CreditEntryKind(StrEnum):
    CHARGE = "charge"
    REFUND = "refund"
    GRANT = "grant"
    ADJUSTMENT = "adjustment"


class BalanceWouldGoNegative(Exception):
    """Raised when a negative-amount ledger entry would take a balance below zero.

    Not only an Adjustment: any entry kind with a negative amount is checked against
    this rule at the store's single choke point (insert_credit_entry).

    The message is a caller-supplied, user-visible string — per house rule it lives
    in defaults.toml (`server.credit_ledger.adjustment_below_zero_message`), not here.
    """


class UnsafeConnectionForLedgerWrite(Exception):
    """Raised when a negative-amount ledger write runs on a connection that cannot
    make the below-zero check race-safe — e.g. one in autocommit mode, where each
    statement commits on its own and the advisory lock the check depends on releases
    before the balance is even read. This is a caller/programming error, not a
    business outcome, so it is refused outright rather than silently allowed to race.
    """


def would_go_negative(*, current_balance: int, amount: int) -> bool:
    """The rule a negative-amount ledger entry is refused, not clamped, against."""
    return current_balance + amount < 0
