"""Maintenance pages: the work board, request forms and the request thread."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.deps import DB, Editor
from app.errors import AppError, ValidationFailed
from app.money import from_minor, to_minor
from app.repositories import outbox as outbox_repo
from app.repositories import audit as audit_repo
from app.repositories import maintenance as repo
from app.repositories import properties as property_repo
from app.repositories import tenants as tenant_repo
from app.repositories import units as unit_repo
from app.schemas import MaintenanceIn, NoteIn, StatusChange, parse
from app.services import maintenance as svc
from app.routes.web.documents_context import doc_context
from app.web import form_dict, int_or_none, redirect, render

router = APIRouter(include_in_schema=False)

STATUSES = ["open", "assigned", "in_progress", "on_hold", "resolved", "closed", "cancelled"]
BOARD_COLUMNS = ["open", "assigned", "in_progress", "on_hold", "resolved"]
PRIORITIES = ["emergency", "high", "medium", "low"]
CATEGORIES = ["plumbing", "electrical", "heating", "appliance", "structural", "pest", "general"]


def _form_data(f: dict) -> dict:
    data = dict(f)
    cost = (f.get("cost") or "").strip()
    try:
        data["cost_minor"] = to_minor(cost) if cost else None
    except ValueError as exc:
        raise ValidationFailed("Please fix the highlighted fields.", {"cost": str(exc)}) from None
    return data


def _form(request, conn, item, f, errors=None, status_code=200):
    return render(request, "maintenance/form.html", status_code, item=item, f=f, errors=errors or {},
                  units=unit_repo.all_for_select(conn), tenants=tenant_repo.all_for_select(conn),
                  priorities=PRIORITIES, categories=CATEGORIES, sla=svc.SLA_HOURS)


@router.get("/maintenance")
def board(request: Request, conn: DB, view: str = "board", status: str = "", priority: str = "",
          category: str = "", property_id: str = "", q: str = "", overdue: str = ""):
    # The board shows one column per working status; closed/cancelled items appear in list view only.
    result = svc.list_requests(
        conn, status=status or None, priority=priority or None, category=category or None, property_id=int_or_none(property_id),
        q=q or None, overdue=overdue == "1", per_page=200 if view == "board" else 50,
        page=int_or_none(request.query_params.get("page")) or 1)
    columns = {s: [i for i in result.items if i["status"] == s] for s in BOARD_COLUMNS}
    return render(request, "maintenance/list.html", page=result, columns=columns, view=view,
                  status=status, priority=priority, category=category, property_id=property_id, q=q,
                  overdue=overdue, statuses=STATUSES, priorities=PRIORITIES, categories=CATEGORIES,
                  properties=property_repo.all_for_select(conn), sla=svc.SLA_HOURS)


@router.get("/maintenance/new")
def request_new(request: Request, conn: DB, user: Editor, unit_id: str = ""):
    return _form(request, conn, None, {"unit_id": unit_id, "priority": "medium", "category": "general"})


@router.post("/maintenance/new")
async def request_create(request: Request, conn: DB, user: Editor):
    f = await form_dict(request)
    try:
        item = svc.create_request(conn, parse(MaintenanceIn, _form_data(f)), actor=user)
    except ValidationFailed as exc:
        return _form(request, conn, None, f, exc.field_errors, 422)
    return redirect(f"/maintenance/{item['id']}", "Maintenance request logged.")


@router.get("/maintenance/{request_id}")
def request_detail(request: Request, request_id: int, conn: DB):
    item = svc.get_request(conn, request_id)
    return render(request, "maintenance/detail.html", item=item, notes=repo.notes(conn, request_id),
                  history=audit_repo.for_entity(conn, "maintenance", request_id), sla=svc.SLA_HOURS,
                  emails=outbox_repo.for_entity(conn, "maintenance", request_id),
                  **doc_context(request, conn, "maintenance", request_id))


@router.get("/maintenance/{request_id}/edit")
def request_edit(request: Request, request_id: int, conn: DB, user: Editor):
    item = svc.get_request(conn, request_id)
    return _form(request, conn, item, {**item, "cost": from_minor(item["cost_minor"])})


@router.post("/maintenance/{request_id}/edit")
async def request_update(request: Request, request_id: int, conn: DB, user: Editor):
    item = svc.get_request(conn, request_id)
    f = await form_dict(request)
    try:
        svc.update_request(conn, request_id, parse(MaintenanceIn, _form_data(f)), actor=user)
    except ValidationFailed as exc:
        return _form(request, conn, item, f, exc.field_errors, 422)
    return redirect(f"/maintenance/{request_id}", "Request updated.")


@router.post("/maintenance/{request_id}/status")
async def request_status(request: Request, request_id: int, conn: DB, user: Editor):
    f = await form_dict(request)
    try:
        svc.change_status(conn, request_id, parse(StatusChange, f), actor=user)
    except AppError as exc:
        detail = next(iter(exc.field_errors.values()), exc.message)
        return redirect(f"/maintenance/{request_id}", f"Status not changed: {detail}")
    return redirect(f"/maintenance/{request_id}", f"Status changed to {f.get('status', '').replace('_', ' ')}.")


@router.post("/maintenance/{request_id}/notes")
async def request_note(request: Request, request_id: int, conn: DB, user: Editor):
    f = await form_dict(request)
    try:
        svc.add_note(conn, request_id, parse(NoteIn, f), actor=user, visible_to_tenant="visible_to_tenant" in f)
    except ValidationFailed:
        return redirect(f"/maintenance/{request_id}", "Write something before adding a note.")
    return redirect(f"/maintenance/{request_id}#notes", "Note added.")
