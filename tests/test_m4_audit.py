"""Milestone 4 — the audit log records who changed what, automatically and reliably."""

import sqlite3

import pytest

from app.db import connect
from app.repositories import audit as audit_repo
from app.services.audit import diff
from tests.conftest import TEST_PASSWORD, ensure_user

TENANT = {"first_name": "Ada", "last_name": "Lovelace", "email": "ada@example.com"}


def _audit(client, **filters):
    conn = connect(client.app.state.settings.db_path)
    try:
        return audit_repo.search(conn, **filters).items
    finally:
        conn.close()


def test_diff_only_lists_changed_fields_and_masks_secrets():
    before = {"id": 1, "phone": "1", "email": "a@x.y", "updated_at": "t1", "password_hash": "abc"}
    after = {"id": 1, "phone": "2", "email": "a@x.y", "updated_at": "t2", "password_hash": "def"}
    changes = diff(before, after)
    assert set(changes) == {"phone", "password_hash"}
    assert changes["phone"] == ["1", "2"]
    assert "abc" not in str(changes) and "def" not in str(changes)


def test_create_and_update_are_recorded_with_before_and_after(client):
    tenant = client.post("/api/tenants", json=TENANT).json()
    client.put(f"/api/tenants/{tenant['id']}", json={**TENANT, "phone": "0123 456789"})

    entries = _audit(client, entity_type="tenant")
    assert [e["action"] for e in entries] == ["update", "create"]  # newest first
    update = entries[0]
    assert update["changes"] == {"phone": [None, "0123 456789"]}
    assert update["user_email"] == "admin@test.local"
    assert update["ip_address"] == "testclient"
    assert entries[1]["changes"]["first_name"] == [None, "Ada"]


def test_saving_without_changes_writes_no_audit_row(client):
    tenant = client.post("/api/tenants", json=TENANT).json()
    client.put(f"/api/tenants/{tenant['id']}", json=TENANT)
    assert len(_audit(client, entity_type="tenant")) == 1  # only the create


def test_failed_change_writes_no_audit_row(client):
    client.post("/api/tenants", json=TENANT)
    other = client.post("/api/tenants", json={**TENANT, "email": "other@example.com"}).json()
    # Clash with the first tenant's email -> the UPDATE fails -> transaction rolls back
    response = client.put(f"/api/tenants/{other['id']}", json={**TENANT, "first_name": "Clash"})
    assert response.status_code == 422
    assert [e["action"] for e in _audit(client, entity_type="tenant")] == ["create", "create"]


def test_archive_and_delete_are_recorded(client):
    tenant = client.post("/api/tenants", json=TENANT).json()
    client.post(f"/api/tenants/{tenant['id']}/archive")
    prop = client.post("/api/properties", json={"name": "P", "address_line1": "1 St", "city": "C",
                                                "postcode": "AB1 2CD"}).json()
    client.delete(f"/api/properties/{prop['id']}")
    actions = {(e["entity_type"], e["action"]) for e in _audit(client)}
    assert ("tenant", "archive") in actions and ("property", "delete") in actions


def test_logins_logouts_and_failures_are_recorded(anon, db_path):
    email = ensure_user(db_path, "viewer")
    anon.post("/login", data={"email": email, "password": "wrong-password"})
    anon.post("/login", data={"email": email, "password": TEST_PASSWORD})
    anon.post("/logout")
    actions = [e["action"] for e in _audit(anon, entity_type="user")]
    assert actions[:3] == ["logout", "login", "login_failed"]


def test_repeated_failed_logins_lock_the_account(anon, db_path):
    email = ensure_user(db_path, "viewer")
    for _ in range(5):
        anon.post("/login", data={"email": email, "password": "wrong-password"})
    response = anon.post("/login", data={"email": email, "password": TEST_PASSWORD})
    assert response.status_code == 401 and "Too many failed attempts" in response.text


def test_password_never_appears_in_audit(client):
    client.post("/users/new", data={"email": "n@test.local", "full_name": "N", "role": "viewer",
                                    "password": "super-secret-pw"})
    assert "super-secret-pw" not in str(_audit(client))


def test_history_panel_on_detail_page(client):
    tenant = client.post("/api/tenants", json=TENANT).json()
    client.put(f"/api/tenants/{tenant['id']}", json={**TENANT, "phone": "0777 000111"})
    page = client.get(f"/tenants/{tenant['id']}").text
    assert "History" in page and "0777 000111" in page and "Test Admin" in page


def test_audit_page_is_admin_only_and_filters(client, make_client):
    client.post("/api/tenants", json=TENANT)
    assert make_client("manager").get("/audit").status_code == 403
    page = client.get("/audit", params={"entity_type": "tenant"})
    assert page.status_code == 200 and "Tenant #" in page.text


def test_audit_rows_cannot_be_altered(client):
    client.post("/api/tenants", json=TENANT)
    conn = connect(client.app.state.settings.db_path)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE audit_log SET user_id = NULL")
    conn.close()
