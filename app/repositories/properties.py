"""SQL for properties."""

from __future__ import annotations

import sqlite3

from app.repositories import base

TABLE = "properties"


def search(conn: sqlite3.Connection, q: str | None = None, page: int = 1, per_page: int = 25) -> base.Page:
    where, params = [], []
    if q:
        where.append("(p.name LIKE ? ESCAPE '\\' OR p.city LIKE ? ESCAPE '\\' OR p.postcode LIKE ? ESCAPE '\\')")
        params += [base.like(q)] * 3
    sql = f"""
        SELECT p.*,
               COUNT(u.id)                                  AS unit_count,
               COALESCE(SUM(u.status = 'occupied'), 0)      AS occupied_count
        FROM properties p
        LEFT JOIN units u ON u.property_id = p.id
        {"WHERE " + " AND ".join(where) if where else ""}
        GROUP BY p.id
        ORDER BY p.name, p.id
    """
    return base.paginate(conn, sql, params, page, per_page)


def all_for_select(conn: sqlite3.Connection) -> list[dict]:
    return base.fetch_all(conn, "SELECT id, name FROM properties ORDER BY name")


def get(conn: sqlite3.Connection, property_id: int) -> dict | None:
    return base.get_by_id(conn, TABLE, property_id)


def create(conn: sqlite3.Connection, data: dict) -> int:
    return base.insert(conn, TABLE, data)


def update(conn: sqlite3.Connection, property_id: int, data: dict) -> None:
    base.update(conn, TABLE, property_id, data)


def delete(conn: sqlite3.Connection, property_id: int) -> None:
    conn.execute("DELETE FROM properties WHERE id = ?", (property_id,))
