"""FastAPI dependencies — small functions FastAPI calls for us before a route runs."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator

from fastapi import Request

from app.db import connect


def get_db(request: Request) -> Iterator[sqlite3.Connection]:
    """One database connection per HTTP request, always closed afterwards."""
    conn = connect(request.app.state.settings.db_path)
    try:
        yield conn
    finally:
        conn.close()
