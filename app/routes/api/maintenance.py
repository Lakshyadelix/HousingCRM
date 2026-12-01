"""JSON API for maintenance requests."""

from __future__ import annotations

from fastapi import APIRouter, Query

from app.deps import DB, Editor
from app.repositories import maintenance as repo
from app.routes.api.tenants import page_json
from app.schemas import Category, MaintenanceIn, NoteIn, Priority, StatusChange
from app.services import maintenance as svc

router = APIRouter(prefix="/api/maintenance", tags=["maintenance"])


@router.get("")
def list_requests(conn: DB, status: str | None = Query(None, description="a status, or 'active'"),
                  priority: Priority | None = None, category: Category | None = None,
                  property_id: int | None = None, q: str | None = None, overdue: bool = False,
                  page: int = Query(1, ge=1)):
    return page_json(svc.list_requests(conn, status=status, priority=priority, category=category,
                                       property_id=property_id, q=q, overdue=overdue, page=page))


@router.get("/{request_id}")
def get_request(request_id: int, conn: DB):
    return {**svc.get_request(conn, request_id), "notes": repo.notes(conn, request_id)}


@router.post("", status_code=201)
def create_request(data: MaintenanceIn, conn: DB, user: Editor):
    return svc.create_request(conn, data, actor=user)


@router.put("/{request_id}")
def update_request(request_id: int, data: MaintenanceIn, conn: DB, user: Editor):
    return svc.update_request(conn, request_id, data, actor=user)


@router.post("/{request_id}/status")
def change_status(request_id: int, data: StatusChange, conn: DB, user: Editor):
    return svc.change_status(conn, request_id, data, actor=user)


@router.post("/{request_id}/notes", status_code=201)
def add_note(request_id: int, data: NoteIn, conn: DB, user: Editor):
    return {"id": svc.add_note(conn, request_id, data, actor=user)}
