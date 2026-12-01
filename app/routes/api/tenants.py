"""JSON API for tenants."""

from __future__ import annotations

from fastapi import APIRouter, Query

from app.deps import DB, Editor
from app.schemas import TenantIn, TenantStatus
from app.services import tenants as svc

router = APIRouter(prefix="/api/tenants", tags=["tenants"])


def page_json(page) -> dict:
    return {"items": page.items, "total": page.total, "page": page.page, "pages": page.pages,
            "per_page": page.per_page}


@router.get("")
def list_tenants(
    conn: DB,
    q: str | None = None,
    status: TenantStatus | None = None,
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100),
):
    """Search tenants by name, email or phone; filter by status; paginated."""
    return page_json(svc.list_tenants(conn, q=q, status=status, page=page, per_page=per_page))


@router.get("/{tenant_id}")
def get_tenant(tenant_id: int, conn: DB):
    return svc.get_tenant(conn, tenant_id)


@router.post("", status_code=201)
def create_tenant(data: TenantIn, conn: DB, user: Editor):
    return svc.create_tenant(conn, data, actor=user)


@router.put("/{tenant_id}")
def update_tenant(tenant_id: int, data: TenantIn, conn: DB, user: Editor):
    return svc.update_tenant(conn, tenant_id, data, actor=user)


@router.post("/{tenant_id}/archive")
def archive_tenant(tenant_id: int, conn: DB, user: Editor):
    return svc.archive_tenant(conn, tenant_id, actor=user)
