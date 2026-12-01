"""Milestone 3 — users, login, sessions and role-based permissions."""

import time

import pytest

from app.security import can, hash_password, sign, unsign, verify_password
from tests.conftest import TEST_PASSWORD, ensure_user

TENANT = {"first_name": "Ada", "last_name": "Lovelace"}


# ------------------------------------------------------------- building blocks
def test_password_hash_is_not_the_password_and_is_salted():
    h1, h2 = hash_password("s3cret-pass"), hash_password("s3cret-pass")
    assert "s3cret-pass" not in h1
    assert h1 != h2                      # different random salt every time
    assert verify_password("s3cret-pass", h1)
    assert not verify_password("wrong-pass", h1)
    assert not verify_password("anything", "garbage")


def test_signed_tokens_detect_tampering_and_expiry():
    token = sign({"uid": 1, "exp": time.time() + 60}, "key")
    assert unsign(token, "key")["uid"] == 1
    assert unsign(token, "other-key") is None
    body, sig = token.split(".")
    forged = sign({"uid": 2, "exp": time.time() + 60}, "attacker-key").split(".")[0] + "." + sig
    assert unsign(forged, "key") is None
    assert unsign(sign({"uid": 1, "exp": time.time() - 1}, "key"), "key") is None


def test_role_permissions():
    assert can("viewer", "view") and not can("viewer", "edit")
    assert can("manager", "edit") and not can("manager", "admin")
    assert can("admin", "admin")


# ------------------------------------------------------------------- login flow
def test_anonymous_web_request_redirects_to_login(anon):
    response = anon.get("/tenants", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/login?next=/tenants"


def test_anonymous_api_request_gets_401(anon):
    assert anon.get("/api/tenants").status_code == 401


def test_health_stays_public(anon):
    assert anon.get("/health").status_code == 200


def test_wrong_password_rejected(anon, db_path):
    email = ensure_user(db_path, "manager")
    response = anon.post("/login", data={"email": email, "password": "nope-nope"})
    assert response.status_code == 401
    assert "Invalid email or password." in response.text
    assert anon.get("/api/tenants").status_code == 401


def test_unknown_email_gets_same_message(anon):
    response = anon.post("/login", data={"email": "ghost@test.local", "password": "whatever1"})
    assert response.status_code == 401 and "Invalid email or password." in response.text


def test_login_then_logout(anon, db_path):
    email = ensure_user(db_path, "viewer")
    response = anon.post("/login", data={"email": email, "password": TEST_PASSWORD, "next": "/properties"},
                         follow_redirects=False)
    assert response.headers["location"] == "/properties"
    assert "httponly" in response.headers["set-cookie"].lower()
    assert anon.get("/api/tenants").status_code == 200
    anon.post("/logout")
    assert anon.get("/api/tenants").status_code == 401


def test_login_ignores_external_next_url(anon, db_path):
    email = ensure_user(db_path, "viewer")
    response = anon.post("/login", data={"email": email, "password": TEST_PASSWORD, "next": "//evil.example"},
                         follow_redirects=False)
    assert response.headers["location"] == "/"


def test_deactivated_user_cannot_log_in(anon, db_path):
    ensure_user(db_path, "viewer", email="gone@test.local", active=False)
    response = anon.post("/login", data={"email": "gone@test.local", "password": TEST_PASSWORD})
    assert response.status_code == 401


def test_deactivating_a_user_ends_their_session(make_client, client):
    viewer = make_client("viewer")
    assert viewer.get("/api/tenants").status_code == 200
    users = client.get("/users").text
    assert "viewer@test.local" in users
    from app.db import connect

    conn = connect(client.app.state.settings.db_path)
    viewer_id = conn.execute("SELECT id FROM users WHERE email = 'viewer@test.local'").fetchone()[0]
    conn.close()
    client.post(f"/users/{viewer_id}/edit", data={"full_name": "Test Viewer", "role": "viewer"})  # unticked = inactive
    assert viewer.get("/api/tenants").status_code == 401


# --------------------------------------------------------------------- roles
def test_viewer_can_read_but_not_write(make_client):
    viewer = make_client("viewer")
    assert viewer.get("/tenants").status_code == 200
    assert viewer.post("/api/tenants", json=TENANT).status_code == 403
    assert viewer.get("/tenants/new").status_code == 403
    assert "+ New tenant" not in viewer.get("/tenants").text


def test_manager_can_edit_but_not_manage_users(make_client):
    manager = make_client("manager")
    assert manager.post("/api/tenants", json=TENANT).status_code == 201
    assert manager.get("/users").status_code == 403


def test_admin_can_create_users(client, anon):
    response = client.post("/users/new", data={"email": "new@test.local", "full_name": "New Person",
                                               "role": "manager", "password": "brand-new-pass"},
                           follow_redirects=False)
    assert response.status_code == 303
    login = anon.post("/login", data={"email": "new@test.local", "password": "brand-new-pass"},
                      follow_redirects=False)
    assert login.status_code == 303


def test_short_password_rejected(client):
    response = client.post("/users/new", data={"email": "x@test.local", "full_name": "X", "role": "viewer",
                                               "password": "short"})
    assert response.status_code == 422


def test_cannot_remove_last_admin(client):
    from app.db import connect

    conn = connect(client.app.state.settings.db_path)
    admin_id = conn.execute("SELECT id FROM users WHERE role = 'admin'").fetchone()[0]
    conn.close()
    response = client.post(f"/users/{admin_id}/edit", data={"full_name": "A", "role": "viewer", "is_active": "1"})
    assert response.status_code == 409 and "last active admin" in response.text


def test_change_own_password_keeps_you_logged_in(make_client, anon):
    manager = make_client("manager")
    response = manager.post("/account/password", data={"current_password": TEST_PASSWORD,
                                                       "new_password": "a-new-password",
                                                       "confirm_password": "a-new-password"})
    assert response.status_code == 200 and "Password changed." in response.text
    assert manager.get("/api/tenants").status_code == 200
    assert anon.post("/login", data={"email": "manager@test.local", "password": TEST_PASSWORD}).status_code == 401


def test_password_change_requires_current_password(make_client):
    manager = make_client("manager")
    response = manager.post("/account/password", data={"current_password": "wrong",
                                                       "new_password": "a-new-password",
                                                       "confirm_password": "a-new-password"})
    assert response.status_code == 422


@pytest.mark.parametrize("origin", ["https://evil.example", "http://attacker.test"])
def test_cross_site_posts_are_blocked(client, origin):
    response = client.post("/api/tenants", json=TENANT, headers={"origin": origin})
    assert response.status_code == 403


def test_same_site_posts_are_allowed(client):
    response = client.post("/api/tenants", json=TENANT, headers={"origin": "http://testserver"})
    assert response.status_code == 201
