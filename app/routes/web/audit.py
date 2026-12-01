"""Audit log viewer (admin only)."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.deps import DB, Admin
from app.repositories import audit as audit_repo
from app.repositories import users as user_repo
from app.web import int_or_none, render

router = APIRouter(include_in_schema=False)


@router.get("/audit")
def audit_list(request: Request, conn: DB, user: Admin, entity_type: str = "", user_id: str = "",
               action: str = "", date_from: str = "", date_to: str = "", page: int = 1):
    result = audit_repo.search(conn, entity_type=entity_type or None, user_id=int_or_none(user_id),
                               action=action or None, date_from=date_from or None, date_to=date_to or None,
                               page=page)
    return render(request, "audit/list.html", page=result, users=user_repo.list_all(conn),
                  entity_types=audit_repo.distinct_values(conn, "entity_type"),
                  actions=audit_repo.distinct_values(conn, "action"),
                  filters={"entity_type": entity_type, "user_id": user_id, "action": action,
                           "date_from": date_from, "date_to": date_to})
