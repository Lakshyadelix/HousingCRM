"""SQL for document metadata (the files themselves live on disk)."""

from __future__ import annotations

import sqlite3

from app.repositories import base

_SELECT = """SELECT d.*, u.full_name AS uploaded_by_name
             FROM documents d LEFT JOIN users u ON u.id = d.uploaded_by"""


def for_entity(conn: sqlite3.Connection, entity_type: str, entity_id: int) -> list[dict]:
    return base.fetch_all(conn, _SELECT + " WHERE d.entity_type = ? AND d.entity_id = ? ORDER BY d.id DESC",
                          (entity_type, entity_id))


def get(conn: sqlite3.Connection, doc_id: int) -> dict | None:
    return base.fetch_one(conn, _SELECT + " WHERE d.id = ?", (doc_id,))


def create(conn: sqlite3.Connection, data: dict) -> int:
    return base.insert(conn, "documents", data)


def delete(conn: sqlite3.Connection, doc_id: int) -> None:
    conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
