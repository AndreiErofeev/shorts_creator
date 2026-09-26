"""Operator CLI (KAN-122): `python -m vidrezo.ops grant-admin|revoke-admin <email>`.

The only code that writes `account.is_admin`; nothing under `api` imports it. Runs against
`VIDREZO_DATABASE_URL`, so admin addresses live in the database, never in git."""

from __future__ import annotations

import argparse
import sys

from psycopg_pool import ConnectionPool

from vidrezo.config import load_config
from vidrezo.domain.email import normalise


def run(pool: ConnectionPool, argv: list[str]) -> int:
    copy = load_config().setting("ops")
    parser = argparse.ArgumentParser(prog="python -m vidrezo.ops")
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("grant-admin", "revoke-admin"):
        commands.add_parser(command).add_argument("email")
    args = parser.parse_args(argv)

    email = normalise(args.email)
    grant = args.command == "grant-admin"
    # Revoke matches any status, so a suspended admin does not come back as one on reactivation.
    with pool.connection() as conn:
        row = conn.execute(
            "UPDATE account SET is_admin = %s"
            " WHERE email = %s AND (status = 'active' OR NOT %s) RETURNING id",
            (grant, email, grant),
        ).fetchone()
    if row is None:
        missing = copy["no_account" if grant else "no_account_any_status"]
        print(missing.format(email=email), file=sys.stderr)
        return 1
    print(copy[args.command.replace("-", "_")].format(email=email, account_id=row[0]))
    return 0


def main() -> None:
    from vidrezo.workers.wiring import build_pool

    with build_pool() as pool:
        sys.exit(run(pool, sys.argv[1:]))


if __name__ == "__main__":
    main()
