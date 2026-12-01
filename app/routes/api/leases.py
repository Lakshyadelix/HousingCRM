"""JSON API for leases, payments and rent."""

from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import APIRouter, Query

from app.deps import DB, Editor
from app.repositories import leases as lease_repo
from app.repositories import rent as rent_repo
from app.routes.api.tenants import page_json
from app.schemas import LeaseEnd, LeaseIn, PaymentIn
from app.services import leases as svc

router = APIRouter(prefix="/api", tags=["leases & rent"])


@router.get("/leases")
def list_leases(conn: DB, q: str | None = None,
                status: Literal["draft", "active", "ended", "terminated"] | None = None,
                page: int = Query(1, ge=1)):
    return page_json(svc.list_leases(conn, status=status, q=q, page=page))


@router.get("/leases/{lease_id}")
def get_lease(lease_id: int, conn: DB):
    return {**svc.get_lease(conn, lease_id), "tenants": lease_repo.tenants(conn, lease_id)}


@router.post("/leases", status_code=201)
def create_lease(data: LeaseIn, conn: DB, user: Editor):
    return svc.create_lease(conn, data, actor=user)


@router.put("/leases/{lease_id}")
def update_lease(lease_id: int, data: LeaseIn, conn: DB, user: Editor):
    return svc.update_lease(conn, lease_id, data, actor=user)


@router.post("/leases/{lease_id}/activate")
def activate_lease(lease_id: int, conn: DB, user: Editor):
    return svc.activate_lease(conn, lease_id, actor=user)


@router.post("/leases/{lease_id}/end")
def end_lease(lease_id: int, data: LeaseEnd, conn: DB, user: Editor):
    return svc.end_lease(conn, lease_id, data, actor=user)


@router.get("/leases/{lease_id}/statement")
def lease_statement(lease_id: int, conn: DB):
    return {"lease_id": lease_id, "balance_minor": rent_repo.balance(conn, lease_id),
            "entries": svc.statement(conn, lease_id)}


@router.get("/leases/{lease_id}/payments")
def lease_payments(lease_id: int, conn: DB):
    svc.get_lease(conn, lease_id)
    return rent_repo.payments(conn, lease_id)


@router.post("/leases/{lease_id}/payments", status_code=201)
def record_payment(lease_id: int, data: PaymentIn, conn: DB, user: Editor):
    payment_id = svc.record_payment(conn, lease_id, data, actor=user)
    return {"id": payment_id, "balance_minor": rent_repo.balance(conn, lease_id)}


@router.post("/rent/generate")
def generate_rent(conn: DB, user: Editor, as_of: date | None = None):
    """Create any missing rent charges up to `as_of` (default today). Safe to run repeatedly."""
    return {"created": svc.generate_rent(conn, as_of=as_of, actor=user)}


@router.get("/rent/arrears")
def arrears(conn: DB, as_of: date | None = None):
    rows = svc.arrears(conn, as_of)
    return {"total_minor": sum(r["balance_minor"] for r in rows), "leases": rows}
