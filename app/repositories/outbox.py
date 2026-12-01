"""SQL for the email outbox."""

from __future__ import annotations

import sqlite3

from app.repositories import base


def enqueue(conn: sqlite3.Connection, msg: dict) -> bool:
    """Queue a message. Returns False if one with the same dedupe_key already exists."""
    cur = conn.execute(
        "INSERT OR IGNORE INTO outbox_emails (kind, dedupe_key, to_address, subject, body, entity_type, entity_id) "
        "VALUES (:kind, :dedupe_key, :to_address, :subject, :body, :entity_type, :entity_id)", msg)
    return cur.rowcount == 1


def pending(conn: sqlite3.Connection, max_attempts: int) -> list[dict]:
    return base.fetch_all(conn, "SELECT * FROM outbox_emails WHERE status = 'queued' "
                                "OR (status = 'failed' AND attempts < ?) ORDER BY id", (max_attempts,))


def mark_sent(conn: sqlite3.Connection, msg_id: int) -> None:
    conn.execute("UPDATE outbox_emails SET status = 'sent', attempts = attempts + 1, last_error = NULL, "
                 "sent_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = ?", (msg_id,))


def mark_failed(conn: sqlite3.Connection, msg_id: int, error: str) -> None:
    conn.execute("UPDATE outbox_emails SET status = 'failed', attempts = attempts + 1, last_error = ? "
                 "WHERE id = ?", (error[:500], msg_id))


def search(conn: sqlite3.Connection, status: str = "", kind: str = "", page: int = 1, per_page: int = 50):
    where, params = [], []
    if status:
        where.append("status = ?"); params.append(status)
    if kind:
        where.append("kind = ?"); params.append(kind)
    sql = "SELECT id, kind, to_address, subject, entity_type, entity_id, status, attempts, last_error, " \
          "created_at, sent_at FROM outbox_emails"
    if where:
        sql += " WHERE " + " AND ".join(where)
    return base.paginate(conn, sql + " ORDER BY id DESC", params, page, per_page)


def get(conn: sqlite3.Connection, msg_id: int) -> dict | None:
    return base.fetch_one(conn, "SELECT * FROM outbox_emails WHERE id = ?", (msg_id,))


def for_entity(conn: sqlite3.Connection, entity_type: str, entity_id: int) -> list[dict]:
    return base.fetch_all(conn, "SELECT id, kind, to_address, subject, status, created_at FROM outbox_emails "
                                "WHERE entity_type = ? AND entity_id = ? ORDER BY id DESC", (entity_type, entity_id))


def counts(conn: sqlite3.Connection) -> dict:
    return {r["status"]: r["n"] for r in base.fetch_all(
        conn, "SELECT status, COUNT(*) AS n FROM outbox_emails GROUP BY status")}


def redact_links(conn: sqlite3.Connection, msg_id: int) -> None:
    """Blank out one-time links (portal invitations) in a message that has been delivered."""
    row = conn.execute("SELECT body FROM outbox_emails WHERE id = ?", (msg_id,)).fetchone()
    if row:
        import re

        body = re.sub(r"/portal/setup/\S+", "/portal/setup/[link removed after sending]", row[0])
        conn.execute("UPDATE outbox_emails SET body = ? WHERE id = ?", (body, msg_id))
