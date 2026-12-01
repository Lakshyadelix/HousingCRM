"""SQL for the audit log (append-only — there is deliberately no update/delete here)."""

from __future__ import annotations

import json
import sqlite3

from app.repositories import base

_SELECT = """
    SELECT a.*, u.full_name AS user_name, u.email AS user_email
    FROM audit_log a
    LEFT JOIN users u ON u.id = a.user_id
"""


def _decode(rows: list[dict]) -> list[dict]:
    for row in rows:
        row["changes"] = json.loads(row["changes"]) if row["changes"] else {}
    return rows


def insert(conn: sqlite3.Connection, data: dict) -> int:
    return base.insert(conn, "audit_log", data)


def for_entity(conn: sqlite3.Connection, entity_type: str, entity_id: int, limit: int = 50) -> list[dict]:
    rows = base.fetch_all(
        conn,
        _SELECT + " WHERE a.entity_type = ? AND a.entity_id = ? ORDER BY a.id DESC LIMIT ?",
        (entity_type, entity_id, limit),
    )
    return _decode(rows)


def search(
    conn: sqlite3.Connection,
    entity_type: str | None = None,
    user_id: int | None = None,
    action: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    page: int = 1,
    per_page: int = 50,
) -> base.Page:
    where, params = [], []
    if entity_type:
        where.append("a.entity_type = ?")
        params.append(entity_type)
    if user_id:
        where.append("a.user_id = ?")
        params.append(user_id)
    if action:
        where.append("a.action = ?")
        params.append(action)
    if date_from:
        where.append("a.occurred_at >= ?")
        params.append(date_from)
    if date_to:
        where.append("a.occurred_at < date(?, '+1 day')")   # include the whole 'to' day
        params.append(date_to)
    sql = _SELECT + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY a.id DESC"
    result = base.paginate(conn, sql, params, page, per_page)
    _decode(result.items)
    return result


def distinct_values(conn: sqlite3.Connection, column: str) -> list[str]:
    if column not in ("entity_type", "action"):
        raise ValueError(column)
    return [r[column] for r in base.fetch_all(conn, f"SELECT DISTINCT {column} FROM audit_log ORDER BY 1")]


def recent_failed_logins(conn: sqlite3.Connection, email: str, minutes: int) -> int:
    """Failed logins for this email in the last N minutes (json_extract reads inside the JSON column)."""
    return base.scalar(
        conn,
        """
        SELECT COUNT(*) FROM audit_log
        WHERE action = 'login_failed'
          AND lower(json_extract(changes, '$.email[1]')) = lower(?)
          AND occurred_at >= strftime('%Y-%m-%dT%H:%M:%fZ', 'now', ?)
        """,
        (email, f"-{minutes} minutes"),
    )
