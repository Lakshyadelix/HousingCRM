"""Shared test fixtures. Every test gets its own throwaway database file."""

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import connect, migrate
from app.main import create_app


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "test.db"


@pytest.fixture
def db(db_path):
    """A migrated, empty database connection."""
    conn = connect(db_path)
    migrate(conn)
    yield conn
    conn.close()


@pytest.fixture
def client(db_path):
    """An HTTP client talking to a fresh app instance (startup/shutdown included)."""
    app = create_app(Settings(db_path=db_path))
    with TestClient(app) as c:
        yield c
