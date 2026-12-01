"""Small generic helpers shared by all repositories.

`insert`/`update`/`get_by_id` build simple SQL for us. Table and column names come
from our own code (never from users) and are checked against a strict pattern;
VALUES are always passed as ? parameters, which is what prevents SQL injection.
"""

from __future__ import annotations

import math
import re
import sqlite3
from dataclasses import dataclass
from typing import Any, Iterable

_IDENTIFIER = re.compile(r"^[a-z_][a-z0-9_]*$")


def _ident(name: str) -> str:
    if not _IDENTIFIER.match(name):
        raise ValueError(f"Unsafe SQL identifier: {name!r}")
    return name


def _params(params):
    """Named parameters (:name) arrive as a dict and must stay a dict; positional ones become a tuple."""
    return params if isinstance(params, dict) else tuple(params)


def fetch_all(conn: sqlite3.Connection, sql: str, params: Iterable[Any] = ()) -> list[dict]:
    return [dict(row) for row in conn.execute(sql, _params(params))]


def fetch_one(conn: sqlite3.Connection, sql: str, params: Iterable[Any] = ()) -> dict | None:
    row = conn.execute(sql, _params(params)).fetchone()
    return dict(row) if row else None


def scalar(conn: sqlite3.Connection, sql: str, params: Iterable[Any] = ()) -> Any:
    row = conn.execute(sql, _params(params)).fetchone()
    return row[0] if row else None


def insert(conn: sqlite3.Connection, table: str, data: dict[str, Any]) -> int:
    columns = ", ".join(_ident(c) for c in data)
    placeholders = ", ".join("?" for _ in data)
    cur = conn.execute(f"INSERT INTO {_ident(table)} ({columns}) VALUES ({placeholders})", tuple(data.values()))
    return cur.lastrowid


def update(conn: sqlite3.Connection, table: str, row_id: int, data: dict[str, Any]) -> None:
    if not data:
        return
    assignments = ", ".join(f"{_ident(c)} = ?" for c in data)
    conn.execute(f"UPDATE {_ident(table)} SET {assignments} WHERE id = ?", (*data.values(), row_id))


def get_by_id(conn: sqlite3.Connection, table: str, row_id: int) -> dict | None:
    return fetch_one(conn, f"SELECT * FROM {_ident(table)} WHERE id = ?", (row_id,))


def like(term: str) -> str:
    """Build a LIKE pattern that treats % and _ typed by the user literally (use with ESCAPE '\\')."""
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


@dataclass
class Page:
    items: list[dict]
    total: int
    page: int
    per_page: int

    @property
    def pages(self) -> int:
        return max(1, math.ceil(self.total / self.per_page))

    @property
    def has_prev(self) -> bool:
        return self.page > 1

    @property
    def has_next(self) -> bool:
        return self.page < self.pages


def paginate(conn: sqlite3.Connection, sql: str, params: Iterable[Any], page: int, per_page: int) -> Page:
    """Run `sql` twice: once to COUNT all matches, once for just this page (LIMIT/OFFSET)."""
    params = tuple(params)
    page = max(1, page)
    total = scalar(conn, f"SELECT COUNT(*) FROM ({sql})", params)
    items = fetch_all(conn, f"{sql} LIMIT ? OFFSET ?", (*params, per_page, (page - 1) * per_page))
    return Page(items=items, total=total, page=page, per_page=per_page)
