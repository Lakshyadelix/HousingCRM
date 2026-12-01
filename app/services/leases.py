"""Leases and rent: the contract lifecycle and the money ledger.

Lease lifecycle (a simple state machine):

    draft ──activate──▶ active ──end──▶ ended
                          └──terminate──▶ terminated

* draft:  being prepared; can be edited freely; no rent is charged.
* active: unit becomes 'occupied', tenants become 'active', rent is charged.
* ended/terminated: unit becomes 'vacant', tenants with no other active lease become 'former'.

Rent: `generate_rent()` creates one charge per due date from the lease start up to
today (or the end date). Re-running it is safe: the UNIQUE constraint on
(lease_id, due_date, description) means existing charges are skipped, never doubled.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from app.errors import Conflict, NotFound, ValidationFailed
from app.repositories import leases as lease_repo
from app.repositories import rent as rent_repo
from app.repositories import tenants as tenant_repo
from app.repositories import units as unit_repo
from app.schemas import LeaseEnd, LeaseIn, PaymentIn
from app.services import audit

EDITABLE_STATUSES = {"draft"}


# ------------------------------------------------------------------ queries
def list_leases(conn, status=None, q=None, page=1):
    return lease_repo.search(conn, status=status, q=q, page=page)


def get_lease(conn: sqlite3.Connection, lease_id: int) -> dict:
    lease = lease_repo.get(conn, lease_id)
    if not lease:
        raise NotFound(f"Lease {lease_id} not found.")
    return lease


def statement(conn, lease_id: int) -> list[dict]:
    get_lease(conn, lease_id)
    return rent_repo.statement(conn, lease_id)


def arrears(conn, as_of: date | None = None) -> list[dict]:
    return rent_repo.arrears(conn, (as_of or date.today()).isoformat())


# ------------------------------------------------------------------ helpers
def _validate_refs(conn, data: LeaseIn) -> None:
    errors = {}
    if not unit_repo.get(conn, data.unit_id):
        errors["unit_id"] = "Choose a unit."
    for tid in data.tenant_ids:
        tenant = tenant_repo.get(conn, tid)
        if not tenant:
            errors["tenant_ids"] = f"Tenant {tid} doesn't exist."
    if errors:
        raise ValidationFailed("Please fix the highlighted fields.", errors)


def _lease_values(data: LeaseIn) -> dict:
    values = data.model_dump(mode="json", exclude={"tenant_ids"})
    return values


def _snapshot(conn, lease_id: int) -> dict:
    """Lease row + its tenant ids, so audit diffs also show tenant changes."""
    row = lease_repo.get_row(conn, lease_id) or {}
    row["tenant_ids"] = [t["id"] for t in lease_repo.tenants(conn, lease_id)]
    return row


def due_dates(start: date, end: date | None, as_of: date, frequency: str, due_day: int) -> list[date]:
    """Every rent due date from `start` up to min(as_of, end). Pure function — easy to test."""
    last = min(as_of, end) if end else as_of
    dates: list[date] = []
    if frequency == "weekly":
        d = start
        while d <= last:
            dates.append(d)
            d += timedelta(days=7)
        return dates
    year, month = start.year, start.month
    while True:
        d = date(year, month, due_day)  # due_day <= 28, so valid in every month (incl. February)
        if d > last:
            break
        if d >= start:
            dates.append(d)
        month += 1
        if month == 13:
            year, month = year + 1, 1
    return dates


# ------------------------------------------------------------------ commands
def create_lease(conn: sqlite3.Connection, data: LeaseIn, actor=None) -> dict:
    _validate_refs(conn, data)
    with conn:
        lease_id = lease_repo.create(conn, {**_lease_values(data), "status": "draft"})
        lease_repo.set_tenants(conn, lease_id, data.tenant_ids)
        audit.record_change(conn, actor, "create", "lease", lease_id, None, _snapshot(conn, lease_id))
    return get_lease(conn, lease_id)


def update_lease(conn: sqlite3.Connection, lease_id: int, data: LeaseIn, actor=None) -> dict:
    lease = get_lease(conn, lease_id)
    if lease["status"] not in EDITABLE_STATUSES:
        raise Conflict("Only draft leases can be edited. End this lease and create a new one to change terms.")
    _validate_refs(conn, data)
    before = _snapshot(conn, lease_id)
    with conn:
        lease_repo.update(conn, lease_id, _lease_values(data))
        lease_repo.set_tenants(conn, lease_id, data.tenant_ids)
        audit.record_change(conn, actor, "update", "lease", lease_id, before, _snapshot(conn, lease_id))
    return get_lease(conn, lease_id)


def activate_lease(conn: sqlite3.Connection, lease_id: int, actor=None, as_of: date | None = None) -> dict:
    lease = get_lease(conn, lease_id)
    if lease["status"] != "draft":
        raise Conflict(f"Only draft leases can be activated (this one is {lease['status']}).")
    if lease_repo.active_for_unit(conn, lease["unit_id"], exclude_lease=lease_id):
        raise Conflict("That unit already has an active lease. End it first.")

    before = _snapshot(conn, lease_id)
    unit_before = unit_repo.get(conn, lease["unit_id"])
    with conn:
        lease_repo.update(conn, lease_id, {"status": "active"})
        audit.record_change(conn, actor, "activate", "lease", lease_id, before, _snapshot(conn, lease_id))

        unit_repo.update(conn, lease["unit_id"], {"status": "occupied"})
        audit.record_change(conn, actor, "update", "unit", lease["unit_id"], unit_before,
                            unit_repo.get(conn, lease["unit_id"]))

        for tenant in lease_repo.tenants(conn, lease_id):
            if tenant["status"] != "active":
                tenant_repo.update(conn, tenant["id"], {"status": "active"})
                audit.record(conn, actor, "update", "tenant", tenant["id"], {"status": [tenant["status"], "active"]})
    generate_rent(conn, as_of=as_of, lease_id=lease_id, actor=actor)
    return get_lease(conn, lease_id)


def end_lease(conn: sqlite3.Connection, lease_id: int, data: LeaseEnd, actor=None) -> dict:
    lease = get_lease(conn, lease_id)
    if lease["status"] != "active":
        raise Conflict("Only active leases can be ended.")
    if data.end_date.isoformat() < lease["start_date"]:
        raise ValidationFailed("End date can't be before the start date.",
                               {"end_date": "End date can't be before the start date."})

    new_status = "terminated" if data.terminated else "ended"
    before = _snapshot(conn, lease_id)
    unit_before = unit_repo.get(conn, lease["unit_id"])
    with conn:
        lease_repo.update(conn, lease_id, {"status": new_status, "end_date": data.end_date.isoformat()})
        removed = rent_repo.delete_charges_after(conn, lease_id, data.end_date.isoformat())
        changes = audit.diff(before, _snapshot(conn, lease_id))
        if removed:
            changes["charges_removed_after_end"] = [None, removed]
        audit.record(conn, actor, "end" if not data.terminated else "terminate", "lease", lease_id, changes)

        unit_repo.update(conn, lease["unit_id"], {"status": "vacant"})
        audit.record_change(conn, actor, "update", "unit", lease["unit_id"], unit_before,
                            unit_repo.get(conn, lease["unit_id"]))

        for tenant in lease_repo.tenants(conn, lease_id):
            if tenant["status"] == "active" and not lease_repo.tenant_has_other_active_lease(conn, tenant["id"], lease_id):
                tenant_repo.update(conn, tenant["id"], {"status": "former"})
                audit.record(conn, actor, "update", "tenant", tenant["id"], {"status": ["active", "former"]})
    return get_lease(conn, lease_id)


def generate_rent(conn: sqlite3.Connection, as_of: date | None = None, lease_id: int | None = None,
                  actor=None) -> int:
    """Create any missing rent charges up to `as_of` for active leases. Returns how many were created."""
    as_of = as_of or date.today()
    leases = [lease_repo.get_row(conn, lease_id)] if lease_id else lease_repo.active(conn)
    created_total = 0
    with conn:
        for lease in leases:
            if not lease or lease["status"] != "active":
                continue
            created = 0
            end = date.fromisoformat(lease["end_date"]) if lease["end_date"] else None
            for due in due_dates(date.fromisoformat(lease["start_date"]), end, as_of,
                                 lease["rent_frequency"], lease["rent_due_day"]):
                created += rent_repo.add_charge(conn, lease["id"], due.isoformat(), lease["rent_minor"])
            if created:
                audit.record(conn, actor, "rent_charged", "lease", lease["id"], {"charges_created": [None, created]})
            created_total += created
    return created_total


def record_payment(conn: sqlite3.Connection, lease_id: int, data: PaymentIn, actor=None) -> int:
    lease = get_lease(conn, lease_id)
    if lease["status"] == "draft":
        raise Conflict("Activate the lease before recording payments.")
    with conn:
        payment_id = rent_repo.add_payment(conn, {
            "lease_id": lease_id,
            **data.model_dump(mode="json"),
            "recorded_by": actor.id if actor else None,
        })
        audit.record(conn, actor, "payment", "lease", lease_id, {
            "payment_id": [None, payment_id], "amount_minor": [None, data.amount_minor],
            "paid_on": [None, data.paid_on.isoformat()], "method": [None, data.method],
        })
    return payment_id
