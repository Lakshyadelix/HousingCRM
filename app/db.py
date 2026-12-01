"""Database layer.

Everything HousingCRM stores lives in ONE SQLite file. This module does two jobs:

1. ``connect()`` opens a connection with the settings every CRM needs:
   foreign keys switched ON (SQLite leaves them OFF by default!) and rows that
   behave like dicts (``row["first_name"]``).

2. ``migrate()`` evolves the schema. Each change to the database structure is a
   numbered SQL file in ``app/migrations/`` (001_..., 002_..., ...). A small
   bookkeeping table, ``schema_migrations``, records which files have already run,
   so each file runs exactly once, in order, inside a transaction. This is the
   same idea that tools like Alembic, Flyway or Rails migrations implement.
"""

from __future__ import annotations

import logging
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("housingcrm.db")

MIGRATIONS_DIR = Path(__file__).parent / "migrations"
_MIGRATION_FILE = re.compile(r"^(\d{3})_[a-z0-9_]+\.sql$")


class MigrationError(RuntimeError):
    """A migration file failed; the database was rolled back to its previous state."""


@dataclass(frozen=True)
class Migration:
    version: str  # "001"
    name: str     # "001_initial_schema"
    path: Path


def connect(db_path: Path | str) -> sqlite3.Connection:
    """Open a connection configured the way the rest of the app expects."""
    if str(db_path) != ":memory:":
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    # check_same_thread=False: FastAPI may open the connection in one worker thread
    # and close it in another. Each request still gets its own connection.
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")   # enforce REFERENCES constraints
    conn.execute("PRAGMA busy_timeout = 5000")  # wait up to 5s if another writer holds the lock
    return conn


def discover_migrations(directory: Path = MIGRATIONS_DIR) -> list[Migration]:
    """Find NNN_description.sql files, sorted by version number."""
    migrations: list[Migration] = []
    for path in sorted(directory.glob("*.sql")):
        match = _MIGRATION_FILE.match(path.name)
        if not match:
            raise MigrationError(
                f"Bad migration filename {path.name!r}: expected NNN_lowercase_description.sql"
            )
        migrations.append(Migration(version=match.group(1), name=path.stem, path=path))

    versions = [m.version for m in migrations]
    duplicates = {v for v in versions if versions.count(v) > 1}
    if duplicates:
        raise MigrationError(f"Duplicate migration version(s): {sorted(duplicates)}")
    return migrations


def _ensure_migrations_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version    TEXT PRIMARY KEY,
            name       TEXT NOT NULL,
            applied_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
        )
        """
    )
    conn.commit()


def applied_versions(conn: sqlite3.Connection) -> set[str]:
    _ensure_migrations_table(conn)
    return {row["version"] for row in conn.execute("SELECT version FROM schema_migrations")}


def current_schema_version(conn: sqlite3.Connection) -> str | None:
    """Highest applied migration version, e.g. "001" (None for an empty database)."""
    _ensure_migrations_table(conn)
    row = conn.execute("SELECT MAX(version) AS v FROM schema_migrations").fetchone()
    return row["v"]


def migrate(conn: sqlite3.Connection, directory: Path = MIGRATIONS_DIR) -> list[str]:
    """Apply every pending migration. Returns the names of the ones that ran."""
    done = applied_versions(conn)
    ran: list[str] = []

    for migration in discover_migrations(directory):
        if migration.version in done:
            continue

        sql = migration.path.read_text(encoding="utf-8")
        # The migration and its bookkeeping row are ONE transaction: either the whole
        # file applies and is recorded, or nothing changes. (SQLite DDL is transactional.)
        # version/name are safe to inline: the filename regex only allows [0-9a-z_].
        script = (
            "BEGIN;\n"
            f"{sql}\n"
            "INSERT INTO schema_migrations (version, name) "
            f"VALUES ('{migration.version}', '{migration.name}');\n"
        )
        # Foreign keys go OFF while a migration runs (this PRAGMA only works outside a
        # transaction), so a migration may rebuild a table that others reference — the
        # SQLite-documented way to change a CHECK constraint (see 005_tenant_portal.sql).
        # Before committing we ask SQLite to verify every reference is still valid.
        conn.execute("PRAGMA foreign_keys = OFF")
        try:
            conn.executescript(script)
            broken = conn.execute("PRAGMA foreign_key_check").fetchall()
            if broken:
                first = dict(broken[0])
                raise sqlite3.IntegrityError(f"{len(broken)} broken foreign key reference(s), e.g. {first}")
            conn.execute("COMMIT")
        except sqlite3.Error as exc:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise MigrationError(f"Migration {migration.name} failed and was rolled back: {exc}") from exc
        finally:
            conn.execute("PRAGMA foreign_keys = ON")

        log.info("Applied migration %s", migration.name)
        ran.append(migration.name)

    return ran


def table_names(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    )
    return [row["name"] for row in rows]
