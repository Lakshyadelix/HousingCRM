"""Milestone 9 — production settings, demo mode and security headers."""

import pytest
from fastapi.testclient import TestClient

from app.config import ConfigError, Settings, load_settings
from app.db import connect
from app.main import create_app
from app.seed import DEMO_USERS

PASSWORDS = {email: password for email, _, _, password in DEMO_USERS}


# ------------------------------------------------------------------ settings
def test_production_refuses_a_missing_or_short_secret_key(monkeypatch):
    monkeypatch.setenv("HOUSINGCRM_ENV", "production")
    monkeypatch.delenv("HOUSINGCRM_SECRET_KEY", raising=False)
    with pytest.raises(ConfigError):
        load_settings()
    monkeypatch.setenv("HOUSINGCRM_SECRET_KEY", "too-short")
    with pytest.raises(ConfigError):
        load_settings()


def test_production_defaults_to_secure_cookies(monkeypatch, tmp_path):
    monkeypatch.setenv("HOUSINGCRM_ENV", "production")
    monkeypatch.setenv("HOUSINGCRM_SECRET_KEY", "x" * 40)
    monkeypatch.setenv("HOUSINGCRM_DB_PATH", str(tmp_path / "p.db"))
    monkeypatch.setenv("HOUSINGCRM_DEMO_MODE", "true")
    settings = load_settings()
    assert settings.is_production and settings.cookie_secure and settings.demo_mode


# ------------------------------------------------------------------ headers
def test_security_headers_and_csp(client):
    headers = client.get("/dashboard").headers
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["x-frame-options"] == "DENY"
    assert "script-src 'self' https://cdn.jsdelivr.net" in headers["content-security-policy"]
    assert "frame-ancestors 'none'" in headers["content-security-policy"]
    assert "strict-transport-security" not in headers          # only in production
    assert "content-security-policy" not in client.get("/docs").headers


def test_templates_contain_no_inline_javascript(client):
    """The CSP forbids inline scripts, so none may sneak back into the pages."""
    for path in ("/dashboard", "/tenants", "/leases", "/maintenance"):
        html = client.get(path).text
        assert "<script>" not in html and "onsubmit=" not in html and "onchange=" not in html, path


# ------------------------------------------------------------------ demo mode
@pytest.fixture
def demo_app(tmp_path):
    return create_app(Settings(db_path=tmp_path / "demo.db", secret_key="s" * 40, env="production",
                               cookie_secure=False, demo_mode=True, admin_password="private-admin-pass"))


def _login(client, email, password):
    return client.post("/login", data={"email": email, "password": password}, follow_redirects=False)


def test_demo_mode_reseeds_on_every_start(demo_app, tmp_path):
    with TestClient(demo_app) as c:
        assert _login(c, "manager@example.com", PASSWORDS["manager@example.com"]).status_code == 303
        c.post("/tenants/new", data={"first_name": "Visitor", "last_name": "Made"})
    conn = connect(tmp_path / "demo.db")
    assert conn.execute("SELECT COUNT(*) FROM tenants").fetchone()[0] == 9
    conn.close()
    with TestClient(demo_app):  # restart
        pass
    conn = connect(tmp_path / "demo.db")
    assert conn.execute("SELECT COUNT(*) FROM tenants").fetchone()[0] == 8   # back to the demo data
    conn.close()


def test_demo_login_page_shows_shared_accounts_but_never_admin(demo_app):
    with TestClient(demo_app) as c:
        html = c.get("/login").text
        assert "manager@example.com" in html and PASSWORDS["manager@example.com"] in html
        assert PASSWORDS["admin@example.com"] not in html
        assert "Public demo" in html


def test_demo_admin_uses_the_private_password_only(demo_app):
    with TestClient(demo_app) as c:
        assert _login(c, "admin@example.com", PASSWORDS["admin@example.com"]).status_code == 401
        assert _login(c, "admin@example.com", "private-admin-pass").status_code == 303


def test_shared_demo_accounts_cannot_be_locked_out_or_repassworded(demo_app):
    with TestClient(demo_app) as c:
        for _ in range(6):
            _login(c, "viewer@example.com", "wrong-password")
        assert _login(c, "viewer@example.com", PASSWORDS["viewer@example.com"]).status_code == 303
        response = c.post("/account/password", data={"current_password": PASSWORDS["viewer@example.com"],
                                                     "new_password": "hijacked-1", "confirm_password": "hijacked-1"})
        assert response.status_code == 403 and "shared demo account" in response.text
        assert "strict-transport-security" in response.headers


def test_lockout_still_applies_outside_demo_mode(make_client, anon):
    make_client("viewer")  # creates viewer@test.local
    for _ in range(5):
        _login(anon, "viewer@test.local", "wrong-password")
    assert _login(anon, "viewer@test.local", "test-password-1").status_code == 401
