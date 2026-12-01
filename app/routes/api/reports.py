"""JSON API for reports — the same numbers the dashboard shows, for spreadsheets or other tools."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter

from app.deps import DB
from app.services import reports

router = APIRouter(prefix="/api/reports", tags=["reports"])


@router.get("/summary")
def summary(conn: DB, property_id: int | None = None, as_of: date | None = None):
    """KPIs, chart series and expiring leases. Money values are integer minor units (pence)."""
    return reports.summary(conn, property_id=property_id, as_of=as_of)
