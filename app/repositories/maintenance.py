"""SQL for maintenance requests and their notes.

SLA (service-level agreement) deadlines are computed in SQL from the priority, so the
board can filter and sort by "overdue" without storing a value that could go stale.
"""

from __future__ import annotations

import sqlite3

from app.repositories import base

TABLE = "maintenance_requests"

# Hours allowed to resolve a request, by priority. Mirrored in services/maintenance.py.
SLA_HOURS = {"emergency": 24, "high": 72, "medium": 168, "low": 336}
ACTIVE_STATUSES = ("open", "assigned", "in_progress", "on_hold")

_SLA_CASE = "CASE m.priority " + " ".join(
    f"WHEN '{p}' THEN '+{h} hours'" for p, h in SLA_HOURS.items()) + " END"

# Inner query adds names and the SLA deadline; outer query derives `overdue` from it.
_INNER = f"""
    SELECT m.*,
           u.label AS unit_label, u.property_id, p.name AS property_name,
           t.first_name || ' ' || t.last_name AS tenant_name,
           datetime(m.reported_at, {_SLA_CASE}) AS due_at
    FROM maintenance_requests m
    JOIN units u      ON u.id = m.unit_id
    JOIN properties p ON p.id = u.property_id
    LEFT JOIN tenants t ON t.id = m.reported_by_tenant_id
"""
_ACTIVE_SQL = ", ".join(f"'{s}'" for s in ACTIVE_STATUSES)
_SELECT = f"""
    SELECT x.*,
           CASE WHEN x.status IN ({_ACTIVE_SQL}) AND x.due_at < datetime('now') THEN 1
                WHEN x.resolved_at IS NOT NULL AND datetime(x.resolved_at) > x.due_at THEN 1
                ELSE 0 END AS overdue
    FROM ({_INNER}) x
"""
_PRIORITY_ORDER = "CASE priority WHEN 'emergency' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END"


def search(conn: sqlite3.Connection, status: str | None = None, priority: str | None = None,
           category: str | None = None, property_id: int | None = None, q: str | None = None,
           overdue: bool = False, page: int = 1, per_page: int = 50) -> base.Page:
    where, params = [], []
    if status == "active":
        where.append(f"status IN ({_ACTIVE_SQL})")
    elif status:
        where.append("status = ?")
        params.append(status)
    for column, value in (("priority", priority), ("category", category), ("property_id", property_id)):
        if value:
            where.append(f"{column} = ?")
            params.append(value)
    if q:
        where.append("(title LIKE ? ESCAPE '\\' OR description LIKE ? ESCAPE '\\' OR assigned_to LIKE ? ESCAPE '\\')")
        params += [base.like(q)] * 3
    if overdue:
        where.append("overdue = 1")
    sql = "SELECT * FROM (" + _SELECT + ")" + (" WHERE " + " AND ".join(where) if where else "")
    sql += f" ORDER BY overdue DESC, {_PRIORITY_ORDER}, reported_at"
    return base.paginate(conn, sql, params, page, per_page)


def get(conn: sqlite3.Connection, request_id: int) -> dict | None:
    return base.fetch_one(conn, _SELECT + " WHERE x.id = ?", (request_id,))


def get_row(conn: sqlite3.Connection, request_id: int) -> dict | None:
    return base.get_by_id(conn, TABLE, request_id)


def for_unit(conn: sqlite3.Connection, unit_id: int) -> list[dict]:
    return base.fetch_all(conn, _SELECT + " WHERE x.unit_id = ? ORDER BY x.reported_at DESC", (unit_id,))


def create(conn: sqlite3.Connection, data: dict) -> int:
    return base.insert(conn, TABLE, data)


def update(conn: sqlite3.Connection, request_id: int, data: dict) -> None:
    base.update(conn, TABLE, request_id, data)


def notes(conn: sqlite3.Connection, request_id: int) -> list[dict]:
    return base.fetch_all(conn, """
        SELECT n.*, u.full_name AS user_name, u.role AS user_role FROM maintenance_notes n
        LEFT JOIN users u ON u.id = n.user_id
        WHERE n.request_id = ? ORDER BY n.created_at, n.id""", (request_id,))


def add_note(conn: sqlite3.Connection, request_id: int, user_id: int | None, body: str,
             visible_to_tenant: bool = False) -> int:
    return base.insert(conn, "maintenance_notes", {"request_id": request_id, "user_id": user_id, "body": body,
                                                   "visible_to_tenant": 1 if visible_to_tenant else 0})
