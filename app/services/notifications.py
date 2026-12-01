"""Email reminders: decide who needs a message, queue it, then deliver the queue.

    run_reminders()
      1. queue_rent_reminders()        leases in arrears  -> primary tenant
      2. queue_maintenance_alerts()    overdue repairs    -> every active manager/admin
      3. deliver()                     queued/failed rows -> the configured mailer

Step 1-2 only ever INSERT OR IGNORE into outbox_emails with a dedupe key, so the job is
idempotent: run it hourly, daily, twice by accident — each reminder goes out once.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from app.config import Settings
from app.mailer import get_mailer
from app.money import format_money
from app.repositories import base
from app.repositories import maintenance as maintenance_repo
from app.repositories import outbox as outbox_repo
from app.repositories import rent as rent_repo
from app.services import audit

# Days overdue at which a tenant gets a reminder. Each stage is sent once per debt:
# the dedupe key includes the oldest unpaid due date, so a NEW missed payment starts again.
REMINDER_STAGES = {3: "first", 14: "second", 30: "final"}
MAX_ATTEMPTS = 5

# Plain-text emails: a separate Jinja environment WITHOUT HTML autoescaping ("&" must stay "&").
# StrictUndefined turns a typo in a template variable into an error instead of a blank.
_emails = Environment(loader=FileSystemLoader(Path(__file__).parent.parent / "templates" / "email"),
                      autoescape=False, undefined=StrictUndefined, keep_trailing_newline=True)


def _render(name: str, **context) -> tuple[str, str]:
    """Templates start with 'Subject: ...' on the first line; the rest is the body."""
    text = _emails.get_template(name).render(**context)
    first, _, body = text.partition("\n")
    subject = " ".join(first.removeprefix("Subject:").split())  # one line, no CR/LF
    return subject, body.lstrip("\n")


render_email = _render  # public name, used by other services (e.g. portal invitations)


@dataclass
class ReminderRun:
    rent_queued: int = 0
    maintenance_queued: int = 0
    skipped_no_email: list[str] = field(default_factory=list)
    sent: int = 0
    failed: int = 0
    backend: str = "outbox"

    def as_dict(self) -> dict:
        return self.__dict__.copy()


def _stage(days_overdue: int) -> int | None:
    reached = [d for d in REMINDER_STAGES if days_overdue >= d]
    return max(reached) if reached else None


def queue_rent_reminders(conn: sqlite3.Connection, settings: Settings, as_of: date, run: ReminderRun) -> None:
    for row in rent_repo.arrears(conn, as_of.isoformat()):
        stage = _stage(row["days_overdue"] or 0)
        if stage is None:
            continue
        tenant = base.fetch_one(conn, """
            SELECT t.first_name, t.last_name, t.email,
                   EXISTS (SELECT 1 FROM users u WHERE u.tenant_id = t.id AND u.is_active = 1) AS has_portal
            FROM lease_tenants lt JOIN tenants t ON t.id = lt.tenant_id
            WHERE lt.lease_id = ? ORDER BY lt.is_primary DESC, t.id LIMIT 1""", (row["lease_id"],))
        if not tenant or not tenant["email"]:
            run.skipped_no_email.append(f"Lease #{row['lease_id']} ({row['tenant_names']})")
            continue
        subject, body = _render(
            "rent_reminder.txt", stage=REMINDER_STAGES[stage], tenant=tenant, lease=row,
            balance=format_money(row["balance_minor"], settings.currency), app_name=settings.app_name,
            portal_link=f"{settings.base_url}/portal/leases/{row['lease_id']}" if tenant["has_portal"] else None)
        if outbox_repo.enqueue(conn, {
            "kind": "rent_arrears", "dedupe_key": f"rent:{row['lease_id']}:{row['oldest_unpaid']}:{stage}",
            "to_address": tenant["email"], "subject": subject, "body": body,
            "entity_type": "lease", "entity_id": row["lease_id"]}):
            run.rent_queued += 1


def queue_maintenance_alerts(conn: sqlite3.Connection, settings: Settings, run: ReminderRun) -> None:
    staff = base.fetch_all(conn, "SELECT id, email, full_name FROM users "
                                 "WHERE is_active = 1 AND role IN ('admin', 'manager') ORDER BY id")
    overdue = maintenance_repo.search(conn, status="active", overdue=True, page=1, per_page=1000).items
    for req in overdue:
        subject, body = _render("maintenance_overdue.txt", req=req, app_name=settings.app_name,
                                link=f"{settings.base_url}/maintenance/{req['id']}")
        for person in staff:
            # due_at is in the key: if the priority changes, the deadline moves and a new alert is due.
            if outbox_repo.enqueue(conn, {
                "kind": "maintenance_overdue", "dedupe_key": f"maint:{req['id']}:{req['due_at']}:{person['id']}",
                "to_address": person["email"], "subject": subject, "body": body,
                "entity_type": "maintenance", "entity_id": req["id"]}):
                run.maintenance_queued += 1


def deliver(conn: sqlite3.Connection, settings: Settings, run: ReminderRun | None = None) -> ReminderRun:
    """Send every queued message (and retry failed ones). One transaction per message."""
    run = run or ReminderRun()
    mailer = get_mailer(settings)
    run.backend = mailer.name
    for msg in outbox_repo.pending(conn, MAX_ATTEMPTS):
        try:
            mailer.send(msg["to_address"], msg["subject"], msg["body"])
        except Exception as exc:  # noqa: BLE001 - any delivery problem is recorded, then retried later
            with conn:
                outbox_repo.mark_failed(conn, msg["id"], f"{type(exc).__name__}: {exc}")
            run.failed += 1
        else:
            with conn:
                outbox_repo.mark_sent(conn, msg["id"])
                if msg["kind"] == "portal_invite" and mailer.name != "outbox":
                    # Once really emailed, the set-password link has no business sitting in our
                    # database where any staff member could read and use it.
                    outbox_repo.redact_links(conn, msg["id"])
            run.sent += 1
    return run


def run_reminders(conn: sqlite3.Connection, settings: Settings, as_of: date | None = None,
                  actor=None) -> ReminderRun:
    run = ReminderRun()
    with conn:  # queueing is one transaction: all reminders for this run, or none
        queue_rent_reminders(conn, settings, as_of or date.today(), run)
        queue_maintenance_alerts(conn, settings, run)
        audit.record(conn, actor, "run_reminders", "system", None,
                     {"queued": [None, run.rent_queued + run.maintenance_queued]})
    return deliver(conn, settings, run)
