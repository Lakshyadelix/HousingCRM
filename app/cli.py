"""Command-line admin tool.

    python -m app.cli migrate                      apply pending schema migrations
    python -m app.cli seed                         load demo data (only into an empty database)
    python -m app.cli status                       show schema version and row counts
    python -m app.cli reset --yes                  DELETE the database, re-create it and seed demo data
    python -m app.cli create-user EMAIL NAME ROLE  add a staff user (prompts for a password)
    python -m app.cli backup [--to FILE]           consistent snapshot of the live database
    python -m app.cli restore FILE --yes           replace the database with a backup (auto-backs-up first)
    python -m app.cli import tenants|properties FILE [--dry-run]   load records from a CSV
    python -m app.cli export KIND [--to FILE]      write tenants/properties/units/leases/payments/maintenance CSV
    python -m app.cli generate-rent                create any rent charges that have fallen due (cron-friendly)
    python -m app.cli send-reminders [--as-of D]   queue + deliver rent and repair reminder emails (cron-friendly)
"""

from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path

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
    backup = sub.add_parser("backup", help="take a consistent backup of the database")
    backup.add_argument("--to", help="destination file (default: data/backups/housingcrm-backup-<time>.db)")
    restore = sub.add_parser("restore", help="restore the database from a backup file")
    restore.add_argument("file")
    restore.add_argument("--yes", action="store_true", help="confirm you want to replace the current data")
    imp = sub.add_parser("import", help="import tenants or properties from a CSV file")
    imp.add_argument("kind", choices=["tenants", "properties"])
    imp.add_argument("file")
    imp.add_argument("--dry-run", action="store_true", help="validate only; save nothing")
    exp = sub.add_parser("export", help="export records to CSV")
    exp.add_argument("kind", choices=["tenants", "properties", "units", "leases", "payments", "maintenance"])
    exp.add_argument("--to", help="output file (default: print to screen)")
    sub.add_parser("generate-rent", help="create rent charges that have fallen due")
    rem = sub.add_parser("send-reminders", help="queue and deliver rent arrears and overdue repair emails")
    rem.add_argument("--as-of", help="pretend today is this date (YYYY-MM-DD), for testing")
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
        if settings.upload_dir.exists():
            import shutil

            shutil.rmtree(settings.upload_dir)
        print(f"Deleted {settings.db_path} and its uploaded files")

    if args.command == "backup":
        from app.backup import BackupError, backup_database, default_backup_path

        try:
            dest = backup_database(settings.db_path, Path(args.to) if args.to else default_backup_path(settings.backup_dir))
        except BackupError as exc:
            print(f"Error: {exc}")
            return 1
        print(f"Backup written to {dest} ({dest.stat().st_size:,} bytes)")
        from app.backup import backup_files

        files = backup_files(settings.upload_dir, dest)
        if files:
            print(f"Uploaded documents copied to {files}")
        return 0

    if args.command == "restore":
        from app.backup import BackupError, restore_database

        if not args.yes:
            print("Refusing to replace the database without --yes")
            return 1
        try:
            version, safety = restore_database(Path(args.file), settings.db_path, settings.backup_dir)
        except BackupError as exc:
            print(f"Error: {exc}")
            return 1
        if safety:
            print(f"Previous database saved to {safety}")
        from app.backup import restore_files

        if restore_files(Path(args.file), settings.upload_dir, safety):
            print("Uploaded documents restored from the backup's -files folder.")
        print(f"Restored {args.file} (schema {version}). Restart the web server to be safe.")

    conn = connect(settings.db_path)
    try:
        ran = migrate(conn)
        if args.command in ("migrate", "seed", "reset"):
            print(f"Migrations applied: {', '.join(ran) if ran else 'none (already up to date)'}")
        if args.command in ("seed", "reset"):
            loaded = seed(conn, upload_dir=settings.upload_dir)
            print("Demo data loaded." if loaded else "Database already has data; seed skipped.")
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
        if args.command == "import":
            from app.services.data_io import import_csv

            text = Path(args.file).read_text(encoding="utf-8-sig")
            result = import_csv(conn, args.kind, text, dry_run=args.dry_run)
            verb = "would be imported" if args.dry_run else "imported"
            print(f"{result.created} of {result.total} {args.kind} {verb}.")
            for err in result.errors:
                print(f"  line {err['line']}: " + "; ".join(f"{k}: {v}" for k, v in err["errors"].items()))
            return 1 if result.errors else 0
        if args.command == "export":
            from app.services.data_io import export_csv

            text = export_csv(conn, args.kind)
            if args.to:
                Path(args.to).write_text(text, encoding="utf-8-sig")  # BOM so Excel detects UTF-8
                print(f"Wrote {text.count(chr(10)) - 1} rows to {args.to}")
            else:
                print(text, end="")
        if args.command == "generate-rent":
            from app.services.leases import generate_rent

            print(f"{generate_rent(conn)} new rent charge(s) created.")
        if args.command == "send-reminders":
            from datetime import date

            from app.services.notifications import run_reminders

            as_of = date.fromisoformat(args.as_of) if args.as_of else None
            run = run_reminders(conn, settings, as_of=as_of)
            print(f"Queued {run.rent_queued} rent reminder(s) and {run.maintenance_queued} repair alert(s). "
                  f"Delivered {run.sent} via {run.backend}, {run.failed} failed.")
            for skipped in run.skipped_no_email:
                print(f"  skipped (no email address): {skipped}")
            if run.failed:
                return 1  # non-zero exit so a scheduler can alert you
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
