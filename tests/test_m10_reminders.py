"""Milestone 10 — email reminders through a transactional outbox."""

from datetime import date, datetime, timedelta, timezone

import pytest

from app import cli, mailer
from app.config import Settings
from app.services import notifications
from app.services.notifications import run_reminders

from tests.conftest import ensure_user


@pytest.fixture
def settings(db_path):
    return Settings(db_path=db_path, secret_key="x")


def make_lease(db, email="tina@example.com", property_name="Smith & Sons Court"):
    """A lease with one unpaid £1,000 charge due 2026-01-01."""
    with db:
        pid = db.execute("INSERT INTO properties (name, address_line1, city, postcode) VALUES (?, '1 St', 'York', 'YO1 1AA')",
                         (property_name,)).lastrowid
        uid = db.execute("INSERT INTO units (property_id, label, status) VALUES (?, 'Flat 9', 'occupied')", (pid,)).lastrowid
        tid = db.execute("INSERT INTO tenants (first_name, last_name, email, status) VALUES ('Tina', 'Test', ?, 'active')",
                         (email,)).lastrowid
        lid = db.execute("INSERT INTO leases (unit_id, start_date, rent_minor, status) VALUES (?, '2026-01-01', 100000, 'active')",
                         (uid,)).lastrowid
        db.execute("INSERT INTO lease_tenants (lease_id, tenant_id, is_primary) VALUES (?, ?, 1)", (lid, tid))
        db.execute("INSERT INTO rent_charges (lease_id, due_date, amount_minor) VALUES (?, '2026-01-01', 100000)", (lid,))
    return lid, uid


def outbox(db, kind=None):
    sql = "SELECT * FROM outbox_emails" + (" WHERE kind = ?" if kind else "") + " ORDER BY id"
    return [dict(r) for r in db.execute(sql, (kind,) if kind else ())]


# ------------------------------------------------------------------ rent reminders
def test_rent_reminder_stages_are_each_sent_once(db, settings):
    lid, _ = make_lease(db)
    assert run_reminders(db, settings, as_of=date(2026, 1, 2)).rent_queued == 0       # 1 day: too early
    assert run_reminders(db, settings, as_of=date(2026, 1, 5)).rent_queued == 1       # 4 days: first
    assert run_reminders(db, settings, as_of=date(2026, 1, 6)).rent_queued == 0       # same stage: no repeat
    assert run_reminders(db, settings, as_of=date(2026, 1, 20)).rent_queued == 1      # 19 days: second
    assert run_reminders(db, settings, as_of=date(2026, 3, 1)).rent_queued == 1       # 59 days: final
    subjects = [m["subject"] for m in outbox(db, "rent_arrears")]
    assert subjects[0].startswith("Reminder: £1,000.00") and subjects[1].startswith("Second") \
        and subjects[2].startswith("Final")
    assert all(m["to_address"] == "tina@example.com" and m["entity_id"] == lid for m in outbox(db))


def test_first_run_on_an_old_debt_sends_only_the_latest_stage(db, settings):
    make_lease(db)
    assert run_reminders(db, settings, as_of=date(2026, 3, 1)).rent_queued == 1
    assert outbox(db)[0]["subject"].startswith("Final")


def test_paid_up_leases_get_nothing(db, settings):
    lid, _ = make_lease(db)
    with db:
        db.execute("INSERT INTO payments (lease_id, paid_on, amount_minor, method) VALUES (?, '2026-01-02', 100000, 'card')",
                   (lid,))
    assert run_reminders(db, settings, as_of=date(2026, 1, 20)).rent_queued == 0


def test_tenant_without_email_is_skipped_and_reported(db, settings):
    make_lease(db, email=None)
    run = run_reminders(db, settings, as_of=date(2026, 1, 20))
    assert run.rent_queued == 0 and "Tina Test" in run.skipped_no_email[0]


def test_plain_text_emails_are_not_html_escaped(db, settings):
    make_lease(db)
    run_reminders(db, settings, as_of=date(2026, 1, 5))
    msg = outbox(db)[0]
    assert "Smith & Sons Court" in msg["subject"] and "&amp;" not in msg["body"]
    assert "\n" not in msg["subject"] and "Dear Tina" in msg["body"]


# ------------------------------------------------------------------ maintenance alerts
def test_overdue_repairs_alert_managers_and_admins_once(db, db_path, settings):
    _, uid = make_lease(db)
    for role in ("admin", "manager", "viewer"):
        ensure_user(db_path, role)
    reported = (datetime.now(timezone.utc) - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with db:
        db.execute("INSERT INTO maintenance_requests (unit_id, title, category, priority, status, reported_at) "
                   "VALUES (?, 'No heating', 'heating', 'emergency', 'open', ?)", (uid, reported))
        db.execute("INSERT INTO maintenance_requests (unit_id, title, category, priority, status, reported_at) "
                   "VALUES (?, 'Loose tile', 'structural', 'low', 'open', ?)", (uid, reported))  # within 14 days
    assert run_reminders(db, settings, as_of=date(2026, 1, 2)).maintenance_queued == 2
    assert {m["to_address"] for m in outbox(db, "maintenance_overdue")} == {"admin@test.local", "manager@test.local"}
    assert run_reminders(db, settings, as_of=date(2026, 1, 2)).maintenance_queued == 0
    assert "/maintenance/" in outbox(db, "maintenance_overdue")[0]["body"]


# ------------------------------------------------------------------ delivery
class FlakyMailer:
    name = "flaky"

    def __init__(self, fail):
        self.fail, self.sent = fail, []

    def send(self, to, subject, body):
        if self.fail:
            raise ConnectionError("mail server down")
        self.sent.append(to)


def test_failed_delivery_is_recorded_and_retried(db, settings, monkeypatch):
    make_lease(db)
    flaky = FlakyMailer(fail=True)
    monkeypatch.setattr(notifications, "get_mailer", lambda s: flaky)
    run = run_reminders(db, settings, as_of=date(2026, 1, 5))
    msg = outbox(db)[0]
    assert run.failed == 1 and msg["status"] == "failed" and "mail server down" in msg["last_error"]
    flaky.fail = False
    assert notifications.deliver(db, settings).sent == 1
    msg = outbox(db)[0]
    assert msg["status"] == "sent" and msg["attempts"] == 2 and msg["last_error"] is None
    assert flaky.sent == ["tina@example.com"]


def test_smtp_backend_uses_starttls_and_login(monkeypatch, tmp_path):
    calls = []

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            calls.append(("connect", host, port))

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def starttls(self):
            calls.append("starttls")

        def login(self, user, password):
            calls.append(("login", user))

        def send_message(self, msg):
            calls.append(("send", msg["To"], msg["Subject"]))

    monkeypatch.setattr(mailer.smtplib, "SMTP", FakeSMTP)
    s = Settings(db_path=tmp_path / "x.db", email_backend="smtp", smtp_host="smtp.example.com", smtp_user="u")
    m = mailer.get_mailer(s)
    m.send("a@example.com", "Hi", "Body")
    assert calls == [("connect", "smtp.example.com", 587), "starttls", ("login", "u"), ("send", "a@example.com", "Hi")]
    demo = Settings(db_path=tmp_path / "x.db", email_backend="smtp", smtp_host="smtp.example.com", demo_mode=True)
    assert mailer.get_mailer(demo).name == "outbox"   # a public demo can never send real email


# ------------------------------------------------------------------ web + CLI
def test_outbox_page_and_run_button(client, db):
    lid, _ = make_lease(db)
    response = client.post("/outbox/run", follow_redirects=False)
    assert response.status_code == 303
    page = client.get("/outbox")
    assert page.status_code == 200 and "Run reminders now" in page.text
    assert db.execute("SELECT COUNT(*) FROM audit_log WHERE action = 'run_reminders'").fetchone()[0] == 1
    msg_id = db.execute("SELECT id FROM outbox_emails").fetchone()
    if msg_id:  # today's date decides whether the test lease has reached a stage
        assert "Dear Tina" in client.get(f"/outbox/{msg_id[0]}").text
        assert "Emails" in client.get(f"/leases/{lid}").text


def test_viewers_cannot_see_the_outbox(make_client):
    viewer = make_client("viewer")
    assert viewer.get("/outbox").status_code == 403
    assert viewer.post("/outbox/run").status_code == 403


def test_cli_send_reminders(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("HOUSINGCRM_DB_PATH", str(tmp_path / "cli.db"))
    assert cli.main(["reset", "--yes"]) == 0
    assert cli.main(["send-reminders"]) == 0
    out = capsys.readouterr().out
    assert "Queued" in out and "via outbox" in out
    assert cli.main(["send-reminders"]) == 0
    assert "Queued 0 rent reminder(s) and 0 repair alert(s)" in capsys.readouterr().out
