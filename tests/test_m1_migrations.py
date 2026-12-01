"""Milestone 1 — the migration runner."""

from tests.conftest import latest_schema_version
import pytest

from app.db import MigrationError, connect, current_schema_version, migrate, table_names

EXPECTED_TABLES = {
    "users", "properties", "units", "tenants", "leases", "lease_tenants",
    "rent_charges", "payments", "maintenance_requests", "audit_log", "schema_migrations",
}


def test_fresh_database_gets_every_table(db):
    assert EXPECTED_TABLES <= set(table_names(db))
    assert current_schema_version(db) == latest_schema_version()


def test_migrate_is_idempotent(db):
    assert migrate(db) == []  # second run applies nothing


def test_bad_migration_filename_is_rejected(tmp_path):
    (tmp_path / "1_oops.sql").write_text("SELECT 1;")
    conn = connect(tmp_path / "x.db")
    with pytest.raises(MigrationError, match="Bad migration filename"):
        migrate(conn, tmp_path)
    conn.close()


def test_failed_migration_rolls_back_completely(tmp_path):
    migrations = tmp_path / "migrations"
    migrations.mkdir()
    (migrations / "001_good.sql").write_text("CREATE TABLE good (id INTEGER PRIMARY KEY);")
    (migrations / "002_broken.sql").write_text(
        "CREATE TABLE half_done (id INTEGER PRIMARY KEY);\n"
        "INSERT INTO table_that_does_not_exist VALUES (1);"
    )
    conn = connect(tmp_path / "x.db")
    with pytest.raises(MigrationError, match="002_broken"):
        migrate(conn, migrations)

    tables = set(table_names(conn))
    assert "good" in tables            # 001 applied and committed
    assert "half_done" not in tables   # 002's partial work was undone
    assert current_schema_version(conn) == "001"
    conn.close()
