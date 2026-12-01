"""Milestone 12 — tenant portal: logins for tenants that can only ever see their own records."""

import re
import shutil
import sqlite3
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import MIGRATIONS_DIR, connect, migrate
from app.errors import Conflict
from app.main import create_app
from app.repositories import outbox as outbox_repo
from app.sample_files import sample_pdf, sample_png
from app.schemas import UserUpdate
from app.seed import DEMO_TENANT_LOGIN, DEMO_USERS, seed
from app.services import notifications
from app.services import users as user_svc

AMARA_EMAIL, AMARA_PASSWORD = DEMO_TENANT_LOGIN


# ------------------------------------------------------------------ fixtures
@pytest.fixture
def seeded(db, tmp_path):
    seed(db, upload_dir=tmp_path / "uploads")
    return db


def one(db, sql, *params):
    row = db.execute(sql, params).fetchone()
    return row[0] if row else None


def ids(db):
    """Handy ids from the seed data."""
    return {
        "amara": one(db, "SELECT id FROM tenants WHERE email = ?", AMARA_EMAIL),
        "ben": one(db, "SELECT id FROM tenants WHERE email = 'ben.hughes@example.com'"),
        "amara_lease": one(db, "SELECT lease_id FROM lease_tenants lt JOIN tenants t ON t.id = lt.tenant_id "
                               "WHERE t.email = ?", AMARA_EMAIL),
        "ben_lease": one(db, "SELECT lease_id FROM lease_tenants lt JOIN tenants t ON t.id = lt.tenant_id "
                             "WHERE t.email = 'ben.hughes@example.com'"),
        "tap": one(db, "SELECT id FROM maintenance_requests WHERE title = 'Kitchen tap dripping'"),
        "boiler": one(db, "SELECT id FROM maintenance_requests WHERE title LIKE 'Boiler%'"),
        "damp_doc": one(db, "SELECT id FROM documents WHERE entity_type = 'maintenance'"),
        "lease_doc": one(db, "SELECT id FROM documents WHERE entity_type = 'lease'"),
    }


def login(app, email, password):
    c = TestClient(app)
    c.__enter__()
    r = c.post("/login", data={"email": email, "password": password}, follow_redirects=False)
    assert r.status_code == 303, r.text
    return c


@pytest.fixture
def amara(app, seeded):
    c = login(app, AMARA_EMAIL, AMARA_PASSWORD)
    yield c
    c.__exit__(None, None, None)


def invite_token(db, tenant_id):
    body = one(db, "SELECT body FROM outbox_emails WHERE kind = 'portal_invite' AND entity_id = ? "
                   "ORDER BY id DESC LIMIT 1", tenant_id)
    return re.search(r"/portal/setup/(\S+)", body).group(1)


# ------------------------------------------------------------------ the schema change
def test_users_table_rebuild_keeps_people_and_every_reference(tmp_path):
    old = tmp_path / "old_migrations"
    old.mkdir()
    for f in sorted(MIGRATIONS_DIR.glob("00[1-4]_*.sql")):
        shutil.copy(f, old / f.name)
    conn = connect(tmp_path / "upgrade.db")
    migrate(conn, old)
    with conn:
        conn.execute("INSERT INTO users (id, email, full_name, password_hash, role) "
                     "VALUES (7, 'a@x.test', 'A', 'hash-a', 'manager')")
        conn.execute("INSERT INTO audit_log (user_id, action, entity_type) VALUES (7, 'login', 'user')")

    assert migrate(conn) == ["005_tenant_portal"]
    assert dict(conn.execute("SELECT id, email, password_hash, role, tenant_id FROM users").fetchone()) == \
        {"id": 7, "email": "a@x.test", "password_hash": "hash-a", "role": "manager", "tenant_id": None}
    assert one(conn, "SELECT u.email FROM audit_log a JOIN users u ON u.id = a.user_id") == "a@x.test"
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert one(conn, "PRAGMA foreign_keys") == 1                          # switched back on
    assert one(conn, "SELECT 1 FROM sqlite_master WHERE name = 'trg_users_updated_at'") == 1
    with pytest.raises(sqlite3.IntegrityError):                          # tenant login needs a tenant
        conn.execute("INSERT INTO users (email, full_name, password_hash, role) VALUES ('t@x', 'T', 'h', 'tenant')")
    with pytest.raises(sqlite3.IntegrityError):                          # staff login must not have one
        conn.execute("INSERT INTO tenants (first_name, last_name) VALUES ('T', 'T')")
        conn.execute("INSERT INTO users (email, full_name, password_hash, role, tenant_id) "
                     "VALUES ('s@x', 'S', 'h', 'viewer', 1)")
    conn.close()


# ------------------------------------------------------------------ the staff / tenant wall
def all_routes(routes):
    """Flatten included routers (this FastAPI version wraps each include_router in an object)."""
    for route in routes:
        if hasattr(route, "original_router"):
            yield from all_routes(route.original_router.routes)
        else:
            yield route


def test_a_tenant_cannot_open_any_staff_route(app, amara):
    """Walk EVERY route the app has. Anything outside /portal must refuse a tenant."""
    public = ("/login", "/logout", "/health", "/static", "/docs", "/redoc", "/openapi.json", "/portal")
    checked = 0
    for route in all_routes(app.routes):
        path = getattr(route, "path", "")
        if path == "/" or path.startswith(public):
            continue
        url = re.sub(r"\{[^}]+\}", "1", path)
        for method in getattr(route, "methods", set()) - {"HEAD", "OPTIONS"}:
            r = amara.request(method, url, follow_redirects=False)
            checked += 1
            if method == "GET" and not url.startswith("/api/"):
                assert r.status_code == 303 and r.headers["location"] == "/portal", (method, url, r.status_code)
            else:
                assert r.status_code == 403, (method, url, r.status_code)
    assert checked > 60


def test_tenants_land_in_their_portal(app, amara, seeded):
    assert amara.get("/", follow_redirects=False).headers["location"] == "/portal"
    page = amara.get("/portal").text
    assert "Hello, Amara" in page and "Riverside Court" in page and "Kitchen tap dripping" in page
    assert "Hughes" not in page and "Boiler" not in page                  # nobody else's data
    assert "/dashboard" not in page and "API docs" not in page            # staff nav is hidden
    assert "tenancy-agreement-amara-okafor.pdf" in page


def test_changing_the_id_in_the_url_gets_a_404(amara, seeded):
    i = ids(seeded)
    assert amara.get(f"/portal/leases/{i['amara_lease']}").status_code == 200
    assert amara.get(f"/portal/leases/{i['ben_lease']}").status_code == 404
    assert amara.get(f"/portal/repairs/{i['tap']}").status_code == 200
    assert amara.get(f"/portal/repairs/{i['boiler']}").status_code == 404
    assert amara.get(f"/portal/documents/{i['lease_doc']}").status_code == 200
    assert amara.get(f"/portal/documents/{i['damp_doc']}").status_code == 404
    assert amara.post(f"/portal/repairs/{i['boiler']}/comments", data={"body": "hi"}).status_code == 404


def test_staff_cannot_use_the_portal(make_client, seeded):
    assert make_client("admin").get("/portal", follow_redirects=False).status_code == 403


# ------------------------------------------------------------------ repairs
def test_reporting_a_repair_only_for_your_own_home(amara, seeded):
    i = ids(seeded)
    ben_unit = one(seeded, "SELECT unit_id FROM leases WHERE id = ?", i["ben_lease"])
    my_unit = one(seeded, "SELECT unit_id FROM leases WHERE id = ?", i["amara_lease"])
    before = one(seeded, "SELECT COUNT(*) FROM maintenance_requests")
    r = amara.post("/portal/repairs/new", data={"unit_id": ben_unit, "title": "Not my flat", "category": "general"})
    assert r.status_code == 422 and one(seeded, "SELECT COUNT(*) FROM maintenance_requests") == before

    r = amara.post("/portal/repairs/new", data={"unit_id": my_unit, "title": "Window won't close",
                                                "category": "structural", "urgent": "1"}, follow_redirects=False)
    assert r.status_code == 303
    row = seeded.execute("SELECT * FROM maintenance_requests ORDER BY id DESC LIMIT 1").fetchone()
    assert (row["unit_id"], row["reported_by_tenant_id"], row["priority"]) == (my_unit, i["amara"], "emergency")
    assert amara.get(r.headers["location"]).status_code == 200


def test_the_previous_tenants_repairs_stay_hidden(amara, seeded):
    i = ids(seeded)
    lease = seeded.execute("SELECT unit_id, start_date FROM leases WHERE id = ?", (i["amara_lease"],)).fetchone()
    before_start = (date.fromisoformat(lease["start_date"]) - timedelta(days=30)).isoformat() + "T09:00:00.000Z"
    with seeded:
        old = seeded.execute("INSERT INTO maintenance_requests (unit_id, title, reported_at) VALUES (?, ?, ?)",
                             (lease["unit_id"], "Old tenant's broken lock", before_start)).lastrowid
        new = seeded.execute("INSERT INTO maintenance_requests (unit_id, title) VALUES (?, ?)",
                             (lease["unit_id"], "Annual gas safety check")).lastrowid
    page = amara.get("/portal/repairs").text
    assert "Annual gas safety check" in page and "Old tenant" not in page
    assert amara.get(f"/portal/repairs/{old}").status_code == 404
    assert amara.get(f"/portal/repairs/{new}").status_code == 200


def test_internal_notes_never_reach_the_tenant(amara, client, seeded):
    tap = ids(seeded)["tap"]
    page = amara.get(f"/portal/repairs/{tap}").text
    assert "plumber is booked" in page and "Internal:" not in page and "Request logged" not in page

    client.post(f"/maintenance/{tap}/notes", data={"body": "Shared update for you"})
    client.post(f"/maintenance/{tap}/notes", data={"body": "Staff only chatter"})
    client.post(f"/maintenance/{tap}/notes", data={"body": "Ticked one", "visible_to_tenant": "1"})
    amara.post(f"/portal/repairs/{tap}/comments", data={"body": "Thursday works for me"})
    page = amara.get(f"/portal/repairs/{tap}").text
    assert "Ticked one" in page and "Thursday works for me" in page
    assert "Shared update for you" not in page and "Staff only chatter" not in page
    staff_page = client.get(f"/maintenance/{tap}").text
    assert "Thursday works for me" in staff_page and "shared with tenant" in staff_page


def test_tenant_photo_upload_goes_on_their_own_repair_only(amara, seeded):
    i = ids(seeded)
    files = {"file": ("leak.png", sample_png(20, 20), "image/png")}
    assert amara.post(f"/portal/repairs/{i['boiler']}/photos", files=files).status_code == 404
    r = amara.post(f"/portal/repairs/{i['tap']}/photos", files=files, follow_redirects=False)
    assert r.status_code == 303
    doc = one(seeded, "SELECT id FROM documents WHERE original_name = 'leak.png' AND entity_id = ?", i["tap"])
    assert doc and amara.get(f"/portal/documents/{doc}").content.startswith(b"\x89PNG")


# ------------------------------------------------------------------ invitations
def test_invite_set_password_and_log_in(app, client, seeded):
    ben = ids(seeded)["ben"]
    r = client.post(f"/tenants/{ben}/portal/invite", follow_redirects=False)
    assert r.status_code == 303
    token = invite_token(seeded, ben)
    stored = one(seeded, "SELECT token_hash FROM portal_invites ORDER BY id DESC LIMIT 1")
    assert token not in stored and len(stored) == 64                     # only the hash is kept
    assert "invited" in client.get(f"/tenants/{ben}").text

    guest = TestClient(app)
    assert guest.get(f"/portal/setup/{token}").status_code == 200
    r = guest.post(f"/portal/setup/{token}", data={"password": "new-pass-123", "confirm_password": "nope"})
    assert r.status_code == 422
    r = guest.post(f"/portal/setup/{token}", data={"password": "new-pass-123", "confirm_password": "new-pass-123"},
                   follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/portal"
    assert "Hello, Ben" in guest.get("/portal").text and "Boiler" in guest.get("/portal").text
    assert TestClient(app).get(f"/portal/setup/{token}").status_code == 404   # single use
    login(app, "ben.hughes@example.com", "new-pass-123")                      # the password works


def test_a_new_invite_cancels_the_old_one_and_links_expire(app, client, seeded):
    ben = ids(seeded)["ben"]
    client.post(f"/tenants/{ben}/portal/invite")
    first = invite_token(seeded, ben)
    client.post(f"/tenants/{ben}/portal/invite")
    second = invite_token(seeded, ben)
    guest = TestClient(app)
    assert guest.get(f"/portal/setup/{first}").status_code == 404
    assert guest.get(f"/portal/setup/{second}").status_code == 200
    with seeded:
        seeded.execute("UPDATE portal_invites SET expires_at = '2000-01-01T00:00:00.000Z'")
    assert guest.get(f"/portal/setup/{second}").status_code == 404
    assert "invite_expired" in client.get(f"/tenants/{ben}").text


def test_switching_off_access_logs_the_tenant_out(app, client, amara, seeded):
    i = ids(seeded)
    assert client.post(f"/tenants/{i['amara']}/portal/access", data={"active": "0"},
                       follow_redirects=False).status_code == 303
    assert amara.get("/portal", follow_redirects=False).headers["location"].startswith("/login")
    client.post(f"/tenants/{i['amara']}/portal/access", data={"active": "1"})
    assert amara.get("/portal").status_code == 200       # same password, same session fingerprint


def test_an_email_already_used_by_staff_is_refused(client, seeded):
    ben = ids(seeded)["ben"]
    with seeded:
        seeded.execute("UPDATE tenants SET email = 'admin@test.local' WHERE id = ?", (ben,))
    r = client.post(f"/tenants/{ben}/portal/invite", follow_redirects=False)
    assert "already+belongs" in r.headers["set-cookie"].replace("%20", "+")
    assert one(seeded, "SELECT COUNT(*) FROM users WHERE tenant_id = ?", ben) == 0


def test_viewers_cannot_invite(make_client, seeded):
    assert make_client("viewer").post(f"/tenants/{ids(seeded)['ben']}/portal/invite").status_code == 403


def test_tenant_logins_are_not_in_user_management(client, seeded):
    amara_user = one(seeded, "SELECT id FROM users WHERE role = 'tenant'")
    assert AMARA_EMAIL not in client.get("/users").text
    assert client.get(f"/users/{amara_user}/edit").status_code == 404
    with pytest.raises(Conflict):
        user_svc.update_user(seeded, amara_user, UserUpdate(full_name="X", role="admin", is_active=True))


# ------------------------------------------------------------------ emails & secrets
def test_rent_reminders_link_to_the_portal_for_tenants_with_a_login(seeded, tmp_path):
    settings = Settings(db_path=tmp_path / "test.db", secret_key="s", base_url="https://crm.example")
    notifications.run_reminders(seeded, settings, as_of=date.today() + timedelta(days=40))
    rows = seeded.execute("SELECT to_address, body FROM outbox_emails WHERE kind = 'rent_arrears'").fetchall()
    assert any(r["to_address"] == AMARA_EMAIL for r in rows)
    for r in rows:
        assert ("https://crm.example/portal/leases/" in r["body"]) == (r["to_address"] == AMARA_EMAIL)


def test_invite_links_are_removed_once_really_emailed(seeded, tmp_path, monkeypatch):
    class FakeSmtp:
        name = "smtp"

        def send(self, to, subject, body):
            pass

    monkeypatch.setattr(notifications, "get_mailer", lambda settings: FakeSmtp())
    settings = Settings(db_path=tmp_path / "test.db", secret_key="s")
    from app.services import portal

    portal.invite_tenant(seeded, settings, ids(seeded)["ben"])
    body = one(seeded, "SELECT body FROM outbox_emails WHERE kind = 'portal_invite'")
    assert "[link removed after sending]" in body and not re.search(r"/portal/setup/[A-Za-z0-9_-]{20,}", body)


def test_setup_tokens_are_kept_out_of_the_logs(app, seeded, caplog):
    with TestClient(app) as guest, caplog.at_level("INFO", logger="housingcrm"):
        guest.get("/portal/setup/super-secret-token-value")
    ours = " | ".join(r.getMessage() for r in caplog.records if r.name.startswith("housingcrm"))
    assert "super-secret-token-value" not in ours and "/portal/setup/[token]" in ours


# ------------------------------------------------------------------ public demo
def test_demo_shows_the_tenant_login_and_protects_it(tmp_path):
    app = create_app(Settings(db_path=tmp_path / "demo.db", secret_key="s" * 40, demo_mode=True,
                              admin_password="private-admin-pass"))
    manager_pw = {e: p for e, _, _, p in DEMO_USERS}["manager@example.com"]
    with TestClient(app) as c:
        assert AMARA_EMAIL in c.get("/login").text
        c.post("/login", data={"email": AMARA_EMAIL, "password": AMARA_PASSWORD})
        r = c.post("/portal/account/password", data={"current_password": AMARA_PASSWORD,
                                                      "new_password": "hijacked-123", "confirm_password": "hijacked-123"})
        assert r.status_code == 403
        c.post("/logout")
        c.post("/login", data={"email": "manager@example.com", "password": manager_pw})
        conn = connect(tmp_path / "demo.db")
        amara_id = one(conn, "SELECT id FROM tenants WHERE email = ?", AMARA_EMAIL)
        conn.close()
        for action in ("invite", "access"):
            r = c.post(f"/tenants/{amara_id}/portal/{action}", data={"active": "0"}, follow_redirects=False)
            assert "shared+demo" in r.headers["set-cookie"].replace("%20", "+")
