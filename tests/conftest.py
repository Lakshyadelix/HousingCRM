"""Shared test fixtures. Every test gets its own throwaway database file."""

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import connect, migrate
from app.main import create_app
from app.repositories import users as user_repo
from app.schemas import UserCreate
from app.services.users import create_user

TEST_PASSWORD = "test-password-1"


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
def app(db_path):
    return create_app(Settings(db_path=db_path, secret_key="test-secret"))


def ensure_user(db_path, role: str, email: str | None = None, active: bool = True) -> str:
    email = email or f"{role}@test.local"
    conn = connect(db_path)
    try:
        migrate(conn)
        if not user_repo.get_by_email(conn, email):
            user = create_user(conn, UserCreate(email=email, full_name=f"Test {role.title()}", role=role,
                                                password=TEST_PASSWORD))
            if not active:
                with conn:
                    conn.execute("UPDATE users SET is_active = 0 WHERE id = ?", (user["id"],))
    finally:
        conn.close()
    return email


@pytest.fixture
def make_client(app, db_path):
    """make_client("viewer") -> a TestClient already logged in with that role. None = not logged in."""
    clients = []

    def _make(role: str | None = "admin") -> TestClient:
        client = TestClient(app)
        client.__enter__()
        clients.append(client)
        if role:
            email = ensure_user(db_path, role)
            response = client.post("/login", data={"email": email, "password": TEST_PASSWORD},
                                   follow_redirects=False)
            assert response.status_code == 303, response.text
        return client

    yield _make
    for client in clients:
        client.__exit__(None, None, None)


@pytest.fixture
def client(make_client):
    """Logged in as an admin (can do everything)."""
    return make_client("admin")


@pytest.fixture
def anon(make_client):
    """Not logged in."""
    return make_client(None)


def latest_schema_version() -> str:
    """The newest migration's version, so tests don't need editing for every new migration."""
    from app.db import discover_migrations

    return discover_migrations()[-1].version
