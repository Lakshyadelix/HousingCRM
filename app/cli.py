"""Command-line admin tool.

    python -m app.cli migrate                      apply pending schema migrations
    python -m app.cli seed                         load demo data (only into an empty database)
    python -m app.cli status                       show schema version and row counts
    python -m app.cli reset --yes                  DELETE the database, re-create it and seed demo data
    python -m app.cli create-user EMAIL NAME ROLE  add a staff user (prompts for a password)
"""

from __future__ import annotations

import argparse
import getpass
import sys

from app.config import load_settings
from app.db import connect, current_schema_version, migrate, table_names
from app.errors import AppError
from app.seed import seed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="HousingCRM admin commands")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("migrate", help="apply pending schema migrations")
    sub.add_parser("seed", help="load demo data into an empty database")
    sub.add_parser("status", help="show schema version and row counts")
    reset = sub.add_parser("reset", help="delete the database and rebuild it with demo data")
    reset.add_argument("--yes", action="store_true", help="confirm you really want to delete all data")
    user = sub.add_parser("create-user", help="add a staff user")
    user.add_argument("email")
    user.add_argument("full_name")
    user.add_argument("role", choices=["admin", "manager", "viewer"])
    user.add_argument("--password", help="password (omit to be prompted securely)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = load_settings()

    if args.command == "reset":
        if not args.yes:
            print("Refusing to delete data without --yes")
            return 1
        for suffix in ("", "-journal", "-wal", "-shm"):
            settings.db_path.with_name(settings.db_path.name + suffix).unlink(missing_ok=True)
        print(f"Deleted {settings.db_path}")

    conn = connect(settings.db_path)
    try:
        ran = migrate(conn)
        if args.command in ("migrate", "seed", "reset"):
            print(f"Migrations applied: {', '.join(ran) if ran else 'none (already up to date)'}")
        if args.command in ("seed", "reset"):
            print("Demo data loaded." if seed(conn) else "Database already has data; seed skipped.")
        if args.command == "status":
            print(f"Database:       {settings.db_path}")
            print(f"Schema version: {current_schema_version(conn) or 'empty'}")
            for name in table_names(conn):
                count = conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
                print(f"  {name:<22}{count:>6} rows")
        if args.command == "create-user":
            from app.schemas import UserCreate, parse
            from app.services.users import create_user

            password = args.password or getpass.getpass("Password (min 8 chars): ")
            try:
                user = create_user(conn, parse(UserCreate, {"email": args.email, "full_name": args.full_name,
                                                            "role": args.role, "password": password}))
            except AppError as exc:
                print(f"Error: {exc.message} {exc.field_errors or ''}")
                return 1
            print(f"Created {user['role']} user {user['email']} (id {user['id']}).")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
