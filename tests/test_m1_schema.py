"""Milestone 1 — business rules the DATABASE enforces, no matter what code runs on top."""

import sqlite3

import pytest

from app.seed import seed


def _property(db) -> int:
    return db.execute(
        "INSERT INTO properties (name, address_line1, city, postcode) VALUES ('P', '1 St', 'Town', 'AB1 2CD')"
    ).lastrowid


def _unit(db, property_id: int, label: str = "Flat 1") -> int:
    return db.execute("INSERT INTO units (property_id, label) VALUES (?, ?)", (property_id, label)).lastrowid


def test_foreign_keys_are_enforced(db):
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        _unit(db, property_id=9999)


def test_cannot_delete_property_that_has_units(db):
    pid = _property(db)
    _unit(db, pid)
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        db.execute("DELETE FROM properties WHERE id = ?", (pid,))


def test_status_values_are_checked(db):
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        db.execute("INSERT INTO tenants (first_name, last_name, status) VALUES ('A', 'B', 'vip')")


def test_unit_labels_unique_within_a_property(db):
    pid = _property(db)
    _unit(db, pid, "Flat 1")
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        _unit(db, pid, "Flat 1")
    _unit(db, _property(db), "Flat 1")  # same label in another building is fine


def test_only_one_active_lease_per_unit(db):
    uid = _unit(db, _property(db))
    sql = "INSERT INTO leases (unit_id, start_date, rent_minor, status) VALUES (?, '2026-01-01', 100000, ?)"
    db.execute(sql, (uid, "active"))
    db.execute(sql, (uid, "ended"))  # historic leases are fine
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        db.execute(sql, (uid, "active"))


def test_lease_cannot_end_before_it_starts(db):
    uid = _unit(db, _property(db))
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        db.execute(
            "INSERT INTO leases (unit_id, start_date, end_date, rent_minor) VALUES (?, '2026-06-01', '2026-01-01', 1)",
            (uid,),
        )


def test_money_cannot_be_negative(db):
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        _ = db.execute(
            "INSERT INTO units (property_id, label, market_rent_minor) VALUES (?, 'X', -5)", (_property(db),)
        )


def test_tenant_email_unique_but_optional(db):
    db.execute("INSERT INTO tenants (first_name, last_name, email) VALUES ('A', 'One', 'a@example.com')")
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        db.execute("INSERT INTO tenants (first_name, last_name, email) VALUES ('B', 'Two', 'A@EXAMPLE.COM')")
    # Many tenants without an email are allowed
    db.execute("INSERT INTO tenants (first_name, last_name) VALUES ('C', 'Three')")
    db.execute("INSERT INTO tenants (first_name, last_name) VALUES ('D', 'Four')")


def test_updated_at_is_stamped_automatically(db):
    tid = db.execute("INSERT INTO tenants (first_name, last_name) VALUES ('A', 'B')").lastrowid
    db.execute("UPDATE tenants SET updated_at = '2000-01-01T00:00:00.000Z' WHERE id = ?", (tid,))
    db.execute("UPDATE tenants SET phone = '0123' WHERE id = ?", (tid,))
    updated_at = db.execute("SELECT updated_at FROM tenants WHERE id = ?", (tid,)).fetchone()[0]
    assert updated_at > "2000-01-01T00:00:00.000Z"


def test_audit_log_is_append_only(db):
    aid = db.execute(
        "INSERT INTO audit_log (action, entity_type, entity_id, changes) "
        "VALUES ('update', 'tenant', 1, '{\"status\": [\"prospect\", \"active\"]}')"
    ).lastrowid
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        db.execute("UPDATE audit_log SET action = 'hacked' WHERE id = ?", (aid,))
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        db.execute("DELETE FROM audit_log WHERE id = ?", (aid,))


def test_audit_changes_must_be_valid_json(db):
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        db.execute("INSERT INTO audit_log (action, entity_type, changes) VALUES ('update', 'tenant', 'not json')")


def test_seed_loads_demo_data_once(db):
    assert seed(db) is True
    counts = {t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
              for t in ("properties", "units", "tenants", "leases", "lease_tenants", "maintenance_requests")}
    assert counts == {"properties": 3, "units": 8, "tenants": 8, "leases": 5,
                      "lease_tenants": 6, "maintenance_requests": 5}
    assert seed(db) is False  # second run is a no-op
