from __future__ import annotations

from enum import StrEnum


class CreditEntryKind(StrEnum):
    CHARGE = "charge"
    REFUND = "refund"
    GRANT = "grant"
    ADJUSTMENT = "adjustment"


# reference_type is NOT NULL (KAN-88 repair, decision D-C): every entry carries one,
# per AC2 and ADR 0001 ("Every ledger entry carries an actor and a reference (Analysis,
# Invite Link, or admin note)"). This is the honest value for a correction that points
# at no upstream object — reference_id stays NULL for these, there being no uuid to
# point at. migrations/0008_credit_entry_reference_type_not_null.sql backfills existing
# rows to this same literal; keep the two in sync if it ever changes.
ADMIN_NOTE_REFERENCE_TYPE = "admin_note"

# The SQLSTATE the database's below-zero trigger (migrations/0007_credit_entry_no_
# overdraft.sql) raises with, and the one insert_credit_entry (src/vidrezo/api/store.py)
# catches to translate into BalanceWouldGoNegative. A custom code, not the message text,
# is what crosses the PL/pgSQL-to-Python boundary — matching on message text would
# duplicate the user-facing string (which lives solely in defaults.toml, per house rule)
# into the trigger. 'VR001': PostgreSQL's own error classes (see the errcodes appendix)
# are either two digits or a handful of specific letter/digit combinations it has already
# claimed (P0, XX, HV, F0, ...); no class of PostgreSQL's is two plain letters like 'VR',
# so a project-prefixed class is the lowest-collision option the format ("five digits
# and/or upper-case ASCII letters, not ending in three zeroes") allows without also
# depending on an officially reserved range, since PostgreSQL's own docs don't define one.
BELOW_ZERO_SQLSTATE = "VR001"


class BalanceWouldGoNegative(Exception):
    """Raised when a negative-amount ledger entry would take a balance below zero.

    Not only an Adjustment: any entry kind with a negative amount is checked against
    this rule at the store's single choke point (insert_credit_entry).

    Two layers enforce it (KAN-88 repair, decision D-A): insert_credit_entry's own
    precondition check, on the normal path, and a database trigger that no bypass
    (raw SQL, a future caller that skips this function) can evade. Either layer
    raises this same exception with the same config-sourced message — the trigger's
    SQLSTATE (BELOW_ZERO_SQLSTATE) is caught and translated at the store seam, so
    callers never see the difference.

    The message is a user-visible string, caller-supplied where a caller passes
    refusal_message or else the config-sourced default (KAN-111) — either way it lives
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
