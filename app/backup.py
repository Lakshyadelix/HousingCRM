"""Backups and restores using SQLite's online backup API.

Why not just copy the .db file? If someone saves a record while the file is being copied,
the copy can be half-old, half-new and corrupt. `Connection.backup()` copies the database
page by page *as a consistent snapshot*, even while the app keeps running.

Restore safety:
1. The backup file is checked first (`PRAGMA integrity_check` + it must be a HousingCRM db).
2. The current database is backed up automatically before it is overwritten.
3. The restore itself also uses the backup API, so it's all-or-nothing.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path


class BackupError(Exception):
    pass


def default_backup_path(backup_dir: Path, label: str = "backup") -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3]
    return backup_dir / f"housingcrm-{label}-{stamp}.db"


def backup_database(db_path: Path, dest: Path) -> Path:
    if not Path(db_path).exists():
        raise BackupError(f"No database at {db_path}")
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(db_path)
    dst = sqlite3.connect(dest)
    try:
        with dst:
            src.backup(dst)
    finally:
        dst.close()
        src.close()
    return dest


def verify_backup(path: Path) -> str:
    """Returns the schema version inside the backup, or raises BackupError."""
    if not Path(path).is_file():
        raise BackupError(f"Backup file not found: {path}")
    try:
        conn = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)
        try:
            if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise BackupError("Backup file failed SQLite's integrity check.")
            row = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
        finally:
            conn.close()
    except sqlite3.DatabaseError as exc:
        raise BackupError(f"Not a HousingCRM database: {exc}") from None
    if not row or not row[0]:
        raise BackupError("Backup has no schema version — not a HousingCRM database.")
    return row[0]


def restore_database(backup_path: Path, db_path: Path, backup_dir: Path) -> tuple[str, Path | None]:
    """Replace the live database with `backup_path`. Returns (schema version, safety-backup path)."""
    version = verify_backup(backup_path)
    safety = None
    if Path(db_path).exists():
        safety = backup_database(db_path, default_backup_path(backup_dir, "pre-restore"))
    src = sqlite3.connect(f"file:{Path(backup_path).as_posix()}?mode=ro", uri=True)
    dst = sqlite3.connect(db_path)
    try:
        with dst:
            src.backup(dst)
    finally:
        dst.close()
        src.close()
    return version, safety
