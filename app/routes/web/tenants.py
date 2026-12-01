"""Tenant pages."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.deps import DB, Editor
from app.errors import ValidationFailed
from app.schemas import TenantIn, parse
from app.repositories import audit as audit_repo
from app.repositories import leases as lease_repo
from app.services import tenants as svc
from app.routes.web.documents_context import doc_context
from app.web import form_dict, redirect, render

router = APIRouter(include_in_schema=False)

STATUSES = ["prospect", "active", "former"]


@router.get("/tenants")
def tenant_list(request: Request, conn: DB, q: str = "", status: str = "", page: int = 1):
    result = svc.list_tenants(conn, q=q or None, status=status or None, page=page)
    return render(request, "tenants/list.html", page=result, q=q, status=status, statuses=STATUSES)


@router.get("/tenants/new")
def tenant_new(request: Request, user: Editor):
    return render(request, "tenants/form.html", tenant=None, f={"status": "prospect"}, statuses=STATUSES)


@router.post("/tenants/new")
async def tenant_create(request: Request, conn: DB, user: Editor):
    f = await form_dict(request)
    try:
        tenant = svc.create_tenant(conn, parse(TenantIn, f), actor=user)
    except ValidationFailed as exc:
        return render(request, "tenants/form.html", 422, tenant=None, f=f, errors=exc.field_errors,
                      statuses=STATUSES)
    return redirect(f"/tenants/{tenant['id']}", "Tenant created.")


@router.get("/tenants/{tenant_id}")
def tenant_detail(request: Request, tenant_id: int, conn: DB):
    tenant = svc.get_tenant(conn, tenant_id)
    return render(request, "tenants/detail.html", t=tenant,
                  history=audit_repo.for_entity(conn, "tenant", tenant_id),
                  leases=lease_repo.for_tenant(conn, tenant_id),
                  **doc_context(request, conn, "tenant", tenant_id))


@router.get("/tenants/{tenant_id}/edit")
def tenant_edit(request: Request, tenant_id: int, conn: DB, user: Editor):
    tenant = svc.get_tenant(conn, tenant_id)
    return render(request, "tenants/form.html", tenant=tenant, f=tenant, statuses=STATUSES)


@router.post("/tenants/{tenant_id}/edit")
async def tenant_update(request: Request, tenant_id: int, conn: DB, user: Editor):
    tenant = svc.get_tenant(conn, tenant_id)
    f = await form_dict(request)
    try:
        svc.update_tenant(conn, tenant_id, parse(TenantIn, f), actor=user)
    except ValidationFailed as exc:
        return render(request, "tenants/form.html", 422, tenant=tenant, f=f, errors=exc.field_errors,
                      statuses=STATUSES)
    return redirect(f"/tenants/{tenant_id}", "Tenant updated.")


@router.post("/tenants/{tenant_id}/archive")
def tenant_archive(tenant_id: int, conn: DB, user: Editor):
    svc.archive_tenant(conn, tenant_id, actor=user)
    return redirect(f"/tenants/{tenant_id}", "Tenant archived (status set to former).")
