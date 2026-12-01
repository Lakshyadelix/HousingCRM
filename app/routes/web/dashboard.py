"""The reporting dashboard (home page after login)."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.deps import DB
from app.repositories import properties as property_repo
from app.services import reports
from app.web import int_or_none, render

router = APIRouter(include_in_schema=False)


@router.get("/dashboard")
def dashboard(request: Request, conn: DB, property_id: str = ""):
    data = reports.summary(conn, property_id=int_or_none(property_id))
    return render(request, "dashboard.html", d=data, property_id=property_id,
                  properties=property_repo.all_for_select(conn))
