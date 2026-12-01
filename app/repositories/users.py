"""SQL for users."""

from __future__ import annotations

import sqlite3

from app.repositories import base

TABLE = "users"
PUBLIC_COLUMNS = "id, email, full_name, role, is_active, created_at, updated_at"


def list_all(conn: sqlite3.Connection) -> list[dict]:
    return base.fetch_all(conn, f"SELECT {PUBLIC_COLUMNS} FROM users ORDER BY is_active DESC, full_name")


def get(conn: sqlite3.Connection, user_id: int) -> dict | None:
    """Includes password_hash — only for authentication code. Never send this row to a page."""
    return base.get_by_id(conn, TABLE, user_id)


def get_public(conn: sqlite3.Connection, user_id: int) -> dict | None:
    return base.fetch_one(conn, f"SELECT {PUBLIC_COLUMNS} FROM users WHERE id = ?", (user_id,))


def get_by_email(conn: sqlite3.Connection, email: str) -> dict | None:
    return base.fetch_one(conn, "SELECT * FROM users WHERE email = ?", (email,))


def count_active_admins(conn: sqlite3.Connection) -> int:
    return base.scalar(conn, "SELECT COUNT(*) FROM users WHERE role = 'admin' AND is_active = 1")


def create(conn: sqlite3.Connection, data: dict) -> int:
    return base.insert(conn, TABLE, data)


def update(conn: sqlite3.Connection, user_id: int, data: dict) -> None:
    base.update(conn, TABLE, user_id, data)
