"""Business actions for tenants."""

from __future__ import annotations

import sqlite3

from app.errors import Conflict, NotFound
from app.repositories import tenants as tenant_repo
from app.schemas import TenantIn
from app.services import audit
from app.services.common import integrity_to_error

TENANT_UNIQUE = {"tenants.email": ("email", "Another tenant already uses this email address.")}


def list_tenants(conn, q=None, status=None, page=1, per_page=20):
    return tenant_repo.search(conn, q=q, status=status, page=page, per_page=per_page)


def get_tenant(conn: sqlite3.Connection, tenant_id: int) -> dict:
    tenant = tenant_repo.get(conn, tenant_id)
    if not tenant:
        raise NotFound(f"Tenant {tenant_id} not found.")
    return tenant


def create_tenant(conn: sqlite3.Connection, data: TenantIn, actor=None) -> dict:
    try:
        with conn:  # one transaction: the insert AND its audit row, or neither
            tenant_id = tenant_repo.create(conn, data.model_dump(mode="json"))
            audit.record_change(conn, actor, "create", "tenant", tenant_id, None, tenant_repo.get(conn, tenant_id))
    except sqlite3.IntegrityError as exc:
        raise integrity_to_error(exc, TENANT_UNIQUE) from None
    return get_tenant(conn, tenant_id)


def update_tenant(conn: sqlite3.Connection, tenant_id: int, data: TenantIn, actor=None) -> dict:
    before = get_tenant(conn, tenant_id)
    try:
        with conn:
            tenant_repo.update(conn, tenant_id, data.model_dump(mode="json"))
            audit.record_change(conn, actor, "update", "tenant", tenant_id, before, tenant_repo.get(conn, tenant_id))
    except sqlite3.IntegrityError as exc:
        raise integrity_to_error(exc, TENANT_UNIQUE) from None
    return get_tenant(conn, tenant_id)


def archive_tenant(conn: sqlite3.Connection, tenant_id: int, actor=None) -> dict:
    """CRMs rarely delete people: we mark them 'former' so their history stays intact."""
    before = get_tenant(conn, tenant_id)
    if conn.execute("SELECT 1 FROM lease_tenants lt JOIN leases l ON l.id = lt.lease_id "
                    "WHERE lt.tenant_id = ? AND l.status = 'active'", (tenant_id,)).fetchone():
        raise Conflict("This tenant is on an active lease. End the lease first.")
    with conn:
        tenant_repo.update(conn, tenant_id, {"status": "former"})
        audit.record_change(conn, actor, "archive", "tenant", tenant_id, before, tenant_repo.get(conn, tenant_id))
    return get_tenant(conn, tenant_id)
