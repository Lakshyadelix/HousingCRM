"""Maintenance requests: a ticketing workflow with a state machine and SLA deadlines.

Allowed status moves (anything else is refused):

    open ──▶ assigned ──▶ in_progress ──▶ resolved ──▶ closed
      │          │             │              │
      │          └──▶ on_hold ◀┘              └──▶ in_progress   (re-opened: the fix didn't hold)
      └──▶ cancelled   (from any not-yet-resolved state)

Why a state machine? Without one, a request can jump from "open" straight to "closed"
and nobody can tell whether the work was ever done. Explicit transitions make the
workflow honest and make reporting (e.g. average time to resolve) trustworthy.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from app.errors import Conflict, NotFound, ValidationFailed
from app.repositories import maintenance as repo
from app.repositories import tenants as tenant_repo
from app.repositories import units as unit_repo
from app.schemas import MaintenanceIn, NoteIn, StatusChange
from app.services import audit

SLA_HOURS = repo.SLA_HOURS

TRANSITIONS: dict[str, set[str]] = {
    "open":        {"assigned", "in_progress", "on_hold", "resolved", "cancelled"},
    "assigned":    {"open", "in_progress", "on_hold", "resolved", "cancelled"},
    "in_progress": {"on_hold", "resolved", "cancelled"},
    "on_hold":     {"assigned", "in_progress", "cancelled"},
    "resolved":    {"closed", "in_progress"},
    "closed":      set(),
    "cancelled":   set(),
}


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def list_requests(conn, **filters):
    return repo.search(conn, **filters)


def get_request(conn: sqlite3.Connection, request_id: int) -> dict:
    request = repo.get(conn, request_id)
    if not request:
        raise NotFound(f"Maintenance request {request_id} not found.")
    request["next_statuses"] = sorted(TRANSITIONS[request["status"]])
    return request


def _validate_refs(conn, data: MaintenanceIn) -> None:
    errors = {}
    if not unit_repo.get(conn, data.unit_id):
        errors["unit_id"] = "Choose a unit."
    if data.reported_by_tenant_id and not tenant_repo.get(conn, data.reported_by_tenant_id):
        errors["reported_by_tenant_id"] = "That tenant doesn't exist."
    if errors:
        raise ValidationFailed("Please fix the highlighted fields.", errors)


def create_request(conn: sqlite3.Connection, data: MaintenanceIn, actor=None) -> dict:
    _validate_refs(conn, data)
    values = data.model_dump(mode="json")
    values["status"] = "assigned" if data.assigned_to else "open"
    with conn:
        request_id = repo.create(conn, values)
        repo.add_note(conn, request_id, actor.id if actor else None,
                      f"Request logged ({data.priority} priority, SLA {SLA_HOURS[data.priority]}h).")
        audit.record_change(conn, actor, "create", "maintenance", request_id, None, repo.get_row(conn, request_id))
    return get_request(conn, request_id)


def update_request(conn: sqlite3.Connection, request_id: int, data: MaintenanceIn, actor=None) -> dict:
    """Edit details (title, priority, contractor, cost...). Status changes go through change_status()."""
    before = get_request(conn, request_id)
    if before["status"] in ("closed", "cancelled"):
        raise Conflict("Closed or cancelled requests can't be edited.")
    _validate_refs(conn, data)
    row_before = repo.get_row(conn, request_id)
    with conn:
        repo.update(conn, request_id, data.model_dump(mode="json"))
        audit.record_change(conn, actor, "update", "maintenance", request_id, row_before,
                            repo.get_row(conn, request_id))
    return get_request(conn, request_id)


def change_status(conn: sqlite3.Connection, request_id: int, data: StatusChange, actor=None) -> dict:
    request = get_request(conn, request_id)
    current, target = request["status"], data.status
    if target == current:
        raise Conflict(f"The request is already {current.replace('_', ' ')}.")
    if target not in TRANSITIONS[current]:
        allowed = ", ".join(s.replace("_", " ") for s in sorted(TRANSITIONS[current])) or "none"
        raise Conflict(f"Can't move from {current.replace('_', ' ')} to {target.replace('_', ' ')}. "
                       f"Allowed: {allowed}.")
    assigned_to = data.assigned_to or request["assigned_to"]
    if target == "assigned" and not assigned_to:
        raise ValidationFailed("Say who it's assigned to.", {"assigned_to": "Required when assigning."})

    values: dict = {"status": target, "assigned_to": assigned_to}
    if target == "resolved":
        values["resolved_at"] = _now()           # the clock stops here (used for SLA + reporting)
    elif current == "resolved" and target == "in_progress":
        values["resolved_at"] = None             # re-opened: the clock restarts

    row_before = repo.get_row(conn, request_id)
    note = f"Status: {current.replace('_', ' ')} → {target.replace('_', ' ')}"
    if target == "assigned" or assigned_to != request["assigned_to"]:
        note += f" (assigned to {assigned_to})"
    if data.note:
        note += f". {data.note}"
    with conn:
        repo.update(conn, request_id, values)
        repo.add_note(conn, request_id, actor.id if actor else None, note)
        audit.record_change(conn, actor, "status_change", "maintenance", request_id, row_before,
                            repo.get_row(conn, request_id))
    return get_request(conn, request_id)


def add_note(conn: sqlite3.Connection, request_id: int, data: NoteIn, actor=None,
             visible_to_tenant: bool = False) -> int:
    """Staff note. Internal unless visible_to_tenant (then it shows in the tenant portal too)."""
    get_request(conn, request_id)
    with conn:
        note_id = repo.add_note(conn, request_id, actor.id if actor else None, data.body, visible_to_tenant)
        audit.record(conn, actor, "note_shared" if visible_to_tenant else "note", "maintenance", request_id,
                     {"note": [None, data.body]})
    return note_id
