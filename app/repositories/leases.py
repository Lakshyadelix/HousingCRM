"""SQL for leases and the lease_tenants join table."""

from __future__ import annotations

import sqlite3

from app.repositories import base

TABLE = "leases"

# GROUP_CONCAT folds the many tenants of a lease into one display string.
_SELECT = """
    SELECT l.*,
           u.label       AS unit_label,
           u.property_id AS property_id,
           p.name        AS property_name,
           (SELECT GROUP_CONCAT(t.first_name || ' ' || t.last_name, ', ')
              FROM lease_tenants lt JOIN tenants t ON t.id = lt.tenant_id
             WHERE lt.lease_id = l.id) AS tenant_names,
           COALESCE((SELECT SUM(amount_minor) FROM rent_charges c WHERE c.lease_id = l.id), 0)
         - COALESCE((SELECT SUM(amount_minor) FROM payments   y WHERE y.lease_id = l.id), 0) AS balance_minor
    FROM leases l
    JOIN units u      ON u.id = l.unit_id
    JOIN properties p ON p.id = u.property_id
"""


def search(conn: sqlite3.Connection, status: str | None = None, q: str | None = None,
           page: int = 1, per_page: int = 25) -> base.Page:
    where, params = [], []
    if status:
        where.append("l.status = ?")
        params.append(status)
    if q:
        where.append("""(p.name LIKE ? ESCAPE '\\' OR u.label LIKE ? ESCAPE '\\' OR EXISTS (
            SELECT 1 FROM lease_tenants lt JOIN tenants t ON t.id = lt.tenant_id
            WHERE lt.lease_id = l.id AND t.first_name || ' ' || t.last_name LIKE ? ESCAPE '\\'))""")
        params += [base.like(q)] * 3
    sql = _SELECT + (" WHERE " + " AND ".join(where) if where else "")
    sql += " ORDER BY CASE l.status WHEN 'active' THEN 0 WHEN 'draft' THEN 1 ELSE 2 END, l.start_date DESC"
    return base.paginate(conn, sql, params, page, per_page)


def get(conn: sqlite3.Connection, lease_id: int) -> dict | None:
    return base.fetch_one(conn, _SELECT + " WHERE l.id = ?", (lease_id,))


def get_row(conn: sqlite3.Connection, lease_id: int) -> dict | None:
    """Just the leases table columns (used for audit diffs)."""
    return base.get_by_id(conn, TABLE, lease_id)


def for_tenant(conn: sqlite3.Connection, tenant_id: int) -> list[dict]:
    return base.fetch_all(conn, _SELECT + """
        WHERE l.id IN (SELECT lease_id FROM lease_tenants WHERE tenant_id = ?)
        ORDER BY l.start_date DESC""", (tenant_id,))


def for_unit(conn: sqlite3.Connection, unit_id: int) -> list[dict]:
    return base.fetch_all(conn, _SELECT + " WHERE l.unit_id = ? ORDER BY l.start_date DESC", (unit_id,))


def active(conn: sqlite3.Connection) -> list[dict]:
    return base.fetch_all(conn, "SELECT * FROM leases WHERE status = 'active' ORDER BY id")


def active_for_unit(conn: sqlite3.Connection, unit_id: int, exclude_lease: int | None = None) -> dict | None:
    return base.fetch_one(conn, "SELECT * FROM leases WHERE unit_id = ? AND status = 'active' AND id != ?",
                          (unit_id, exclude_lease or 0))


def tenants(conn: sqlite3.Connection, lease_id: int) -> list[dict]:
    return base.fetch_all(conn, """
        SELECT t.*, lt.is_primary FROM lease_tenants lt JOIN tenants t ON t.id = lt.tenant_id
        WHERE lt.lease_id = ? ORDER BY lt.is_primary DESC, t.last_name""", (lease_id,))


def tenant_has_other_active_lease(conn: sqlite3.Connection, tenant_id: int, lease_id: int) -> bool:
    return bool(base.scalar(conn, """
        SELECT 1 FROM lease_tenants lt JOIN leases l ON l.id = lt.lease_id
        WHERE lt.tenant_id = ? AND l.status = 'active' AND l.id != ?""", (tenant_id, lease_id)))


def create(conn: sqlite3.Connection, data: dict) -> int:
    return base.insert(conn, TABLE, data)


def update(conn: sqlite3.Connection, lease_id: int, data: dict) -> None:
    base.update(conn, TABLE, lease_id, data)


def set_tenants(conn: sqlite3.Connection, lease_id: int, tenant_ids: list[int]) -> None:
    conn.execute("DELETE FROM lease_tenants WHERE lease_id = ?", (lease_id,))
    conn.executemany(
        "INSERT INTO lease_tenants (lease_id, tenant_id, is_primary) VALUES (?, ?, ?)",
        [(lease_id, tid, 1 if i == 0 else 0) for i, tid in enumerate(tenant_ids)],
    )
