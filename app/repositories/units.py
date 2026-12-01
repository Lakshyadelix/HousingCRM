"""SQL for units."""

from __future__ import annotations

import sqlite3

from app.repositories import base

TABLE = "units"

_SELECT = """
    SELECT u.*, p.name AS property_name
    FROM units u
    JOIN properties p ON p.id = u.property_id
"""


def search(
    conn: sqlite3.Connection,
    q: str | None = None,
    property_id: int | None = None,
    status: str | None = None,
    page: int = 1,
    per_page: int = 25,
) -> base.Page:
    where, params = [], []
    if q:
        where.append("(u.label LIKE ? ESCAPE '\\' OR p.name LIKE ? ESCAPE '\\')")
        params += [base.like(q)] * 2
    if property_id:
        where.append("u.property_id = ?")
        params.append(property_id)
    if status:
        where.append("u.status = ?")
        params.append(status)
    sql = _SELECT + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY p.name, u.label"
    return base.paginate(conn, sql, params, page, per_page)


def for_property(conn: sqlite3.Connection, property_id: int) -> list[dict]:
    return base.fetch_all(conn, _SELECT + " WHERE u.property_id = ? ORDER BY u.label", (property_id,))


def all_for_select(conn: sqlite3.Connection, status: str | None = None) -> list[dict]:
    sql = "SELECT u.id, p.name || ' — ' || u.label AS name, u.status, u.market_rent_minor " \
          "FROM units u JOIN properties p ON p.id = u.property_id"
    params: tuple = ()
    if status:
        sql += " WHERE u.status = ?"
        params = (status,)
    return base.fetch_all(conn, sql + " ORDER BY p.name, u.label", params)


def get(conn: sqlite3.Connection, unit_id: int) -> dict | None:
    return base.fetch_one(conn, _SELECT + " WHERE u.id = ?", (unit_id,))


def create(conn: sqlite3.Connection, data: dict) -> int:
    return base.insert(conn, TABLE, data)


def update(conn: sqlite3.Connection, unit_id: int, data: dict) -> None:
    base.update(conn, TABLE, unit_id, data)


def delete(conn: sqlite3.Connection, unit_id: int) -> None:
    conn.execute("DELETE FROM units WHERE id = ?", (unit_id,))
