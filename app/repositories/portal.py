"""SQL for the tenant portal. EVERY query here takes the tenant's id and filters by it.

This is the heart of multi-tenant safety. A portal URL like /portal/leases/7 contains an id
the tenant can change to 8, 9, 10... (an "IDOR" — insecure direct object reference — is
when the server then happily shows lease 8). So we never load a record by id alone in the
portal: we load "lease 7 IF tenant 3 is on it", and a miss is a plain 404 (not 403, which
would confirm that lease 8 exists).
"""

from __future__ import annotations

import sqlite3

from app.repositories import base
from app.repositories import leases as lease_repo
from app.repositories import maintenance as maintenance_repo

# ------------------------------------------------------------------ leases
_MY_LEASE = "l.id IN (SELECT lease_id FROM lease_tenants WHERE tenant_id = :tenant) AND l.status != 'draft'"


def leases(conn: sqlite3.Connection, tenant_id: int) -> list[dict]:
    return base.fetch_all(conn, lease_repo._SELECT + f" WHERE {_MY_LEASE} ORDER BY l.start_date DESC",
                          {"tenant": tenant_id})


def lease(conn: sqlite3.Connection, tenant_id: int, lease_id: int) -> dict | None:
    return base.fetch_one(conn, lease_repo._SELECT + f" WHERE l.id = :lease AND {_MY_LEASE}",
                          {"tenant": tenant_id, "lease": lease_id})


def active_units(conn: sqlite3.Connection, tenant_id: int) -> list[dict]:
    """Homes the tenant can report a repair for: units of their ACTIVE leases."""
    return base.fetch_all(conn, """
        SELECT u.id, u.label, p.name AS property_name FROM leases l
        JOIN lease_tenants lt ON lt.lease_id = l.id
        JOIN units u ON u.id = l.unit_id JOIN properties p ON p.id = u.property_id
        WHERE lt.tenant_id = ? AND l.status = 'active' ORDER BY p.name, u.label""", (tenant_id,))


# ------------------------------------------------------------------ repairs
# A tenant sees a repair if they reported it, OR it is on a home they rent and was reported
# while their lease was running. The date window matters: without it, a new tenant would see
# the previous tenant's repair requests (and comments) for the same flat.
_MY_REPAIR = """(x.reported_by_tenant_id = :tenant OR EXISTS (
    SELECT 1 FROM leases l JOIN lease_tenants lt ON lt.lease_id = l.id
    WHERE lt.tenant_id = :tenant AND l.unit_id = x.unit_id AND l.status != 'draft'
      AND date(x.reported_at) >= l.start_date
      AND (l.end_date IS NULL OR date(x.reported_at) <= l.end_date)))"""


def repairs(conn: sqlite3.Connection, tenant_id: int) -> list[dict]:
    return base.fetch_all(conn, maintenance_repo._SELECT + f" WHERE {_MY_REPAIR} ORDER BY x.reported_at DESC",
                          {"tenant": tenant_id})


def repair(conn: sqlite3.Connection, tenant_id: int, request_id: int) -> dict | None:
    return base.fetch_one(conn, maintenance_repo._SELECT + f" WHERE x.id = :id AND {_MY_REPAIR}",
                          {"tenant": tenant_id, "id": request_id})


def visible_notes(conn: sqlite3.Connection, request_id: int) -> list[dict]:
    """Only notes staff chose to share, plus the tenant's own comments. Internal notes never leave."""
    return base.fetch_all(conn, """
        SELECT n.id, n.body, n.created_at, n.user_id, u.full_name AS user_name, u.role AS user_role
        FROM maintenance_notes n LEFT JOIN users u ON u.id = n.user_id
        WHERE n.request_id = ? AND n.visible_to_tenant = 1 ORDER BY n.created_at, n.id""", (request_id,))


# ------------------------------------------------------------------ documents
def documents(conn: sqlite3.Connection, tenant_id: int) -> list[dict]:
    """Files on the tenant's own record, their leases, and repairs they can see."""
    return base.fetch_all(conn, f"""
        SELECT d.id, d.entity_type, d.entity_id, d.original_name, d.content_type, d.size_bytes, d.uploaded_at
        FROM documents d
        WHERE (d.entity_type = 'tenant' AND d.entity_id = :tenant)
           OR (d.entity_type = 'lease' AND d.entity_id IN (SELECT l.id FROM leases l WHERE {_MY_LEASE}))
           OR (d.entity_type = 'maintenance' AND d.entity_id IN (SELECT x.id FROM ({maintenance_repo._SELECT}) x
                                                                 WHERE {_MY_REPAIR}))
        ORDER BY d.id DESC""", {"tenant": tenant_id})


# ------------------------------------------------------------------ invites
def latest_invite(conn: sqlite3.Connection, user_id: int) -> dict | None:
    return base.fetch_one(conn, "SELECT * FROM portal_invites WHERE user_id = ? ORDER BY id DESC LIMIT 1",
                          (user_id,))


def invite_by_hash(conn: sqlite3.Connection, token_hash: str) -> dict | None:
    return base.fetch_one(conn, """
        SELECT i.*, u.email, u.full_name, u.tenant_id, u.is_active FROM portal_invites i
        JOIN users u ON u.id = i.user_id WHERE i.token_hash = ?""", (token_hash,))
