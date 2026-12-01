"""SQL for tenants."""

from __future__ import annotations

import sqlite3

from app.repositories import base

TABLE = "tenants"


def search(
    conn: sqlite3.Connection,
    q: str | None = None,
    status: str | None = None,
    page: int = 1,
    per_page: int = 20,
) -> base.Page:
    where, params = [], []
    if q:
        where.append(
            "(first_name || ' ' || last_name LIKE ? ESCAPE '\\' "
            "OR email LIKE ? ESCAPE '\\' OR phone LIKE ? ESCAPE '\\')"
        )
        params += [base.like(q)] * 3
    if status:
        where.append("status = ?")
        params.append(status)
    sql = "SELECT * FROM tenants" + (" WHERE " + " AND ".join(where) if where else "")
    sql += " ORDER BY last_name, first_name, id"
    return base.paginate(conn, sql, params, page, per_page)


def all_for_select(conn: sqlite3.Connection) -> list[dict]:
    return base.fetch_all(
        conn,
        "SELECT id, first_name || ' ' || last_name AS name, status FROM tenants "
        "WHERE status != 'former' ORDER BY last_name, first_name",
    )


def get(conn: sqlite3.Connection, tenant_id: int) -> dict | None:
    return base.get_by_id(conn, TABLE, tenant_id)


def create(conn: sqlite3.Connection, data: dict) -> int:
    return base.insert(conn, TABLE, data)


def update(conn: sqlite3.Connection, tenant_id: int, data: dict) -> None:
    base.update(conn, TABLE, tenant_id, data)
