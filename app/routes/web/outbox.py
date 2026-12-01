"""Email outbox: every reminder the CRM has queued or sent, plus a "run now" button."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.deps import DB, Editor
from app.errors import NotFound
from app.mailer import get_mailer
from app.repositories import outbox as outbox_repo
from app.services import notifications
from app.web import redirect, render

router = APIRouter(include_in_schema=False)

KINDS = ["rent_arrears", "maintenance_overdue", "portal_invite"]


@router.get("/outbox")
def outbox_list(request: Request, conn: DB, user: Editor, status: str = "", kind: str = "", page: int = 1):
    settings = request.app.state.settings
    return render(request, "outbox/list.html", page=outbox_repo.search(conn, status, kind, page),
                  counts=outbox_repo.counts(conn), kinds=KINDS, filters={"status": status, "kind": kind},
                  backend=get_mailer(settings).name, stages=notifications.REMINDER_STAGES)


@router.post("/outbox/run")
def outbox_run(request: Request, conn: DB, user: Editor):
    run = notifications.run_reminders(conn, request.app.state.settings, actor=user)
    message = (f"Reminders run: {run.rent_queued} rent and {run.maintenance_queued} repair email(s) queued; "
               f"{run.sent} delivered, {run.failed} failed.")
    if run.skipped_no_email:
        message += f" Skipped (no email address): {', '.join(run.skipped_no_email)}."
    return redirect("/outbox", message)


@router.get("/outbox/{msg_id}")
def outbox_detail(request: Request, msg_id: int, conn: DB, user: Editor):
    msg = outbox_repo.get(conn, msg_id)
    if not msg:
        raise NotFound(f"Email {msg_id} not found.")
    return render(request, "outbox/detail.html", msg=msg)
