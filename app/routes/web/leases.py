"""Lease and rent pages."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Request

from app.deps import DB, Editor
from app.errors import AppError, ValidationFailed
from app.money import from_minor, to_minor
from app.repositories import outbox as outbox_repo
from app.repositories import audit as audit_repo
from app.repositories import leases as lease_repo
from app.repositories import rent as rent_repo
from app.repositories import tenants as tenant_repo
from app.repositories import units as unit_repo
from app.schemas import LeaseEnd, LeaseIn, PaymentIn, parse
from app.services import leases as svc
from app.routes.web.documents_context import doc_context
from app.web import form_dict, redirect, render

router = APIRouter(include_in_schema=False)

STATUSES = ["draft", "active", "ended", "terminated"]
METHODS = ["bank_transfer", "card", "cash", "cheque", "other"]


async def _lease_form_data(request: Request) -> tuple[dict, dict]:
    """Returns (raw form for re-display, cleaned data for validation)."""
    form = await request.form()
    f = {k: v for k, v in form.items() if isinstance(v, str)}
    f["tenant_ids"] = [v for v in form.getlist("tenant_ids") if v]
    # Keep the primary tenant first: the "primary" radio picks which ticked tenant leads.
    primary = f.get("primary_tenant")
    if primary in f["tenant_ids"]:
        f["tenant_ids"].remove(primary)
        f["tenant_ids"].insert(0, primary)
    data, errors = dict(f), {}
    for field in ("rent", "deposit"):
        try:
            data[f"{field}_minor"] = to_minor(f.get(field) or "0")
        except ValueError as exc:
            errors[field] = str(exc)
    if errors:
        raise ValidationFailed("Please fix the highlighted fields.", errors)
    return f, data


def _form(request, conn, lease, f, errors=None, status_code=200):
    units = unit_repo.all_for_select(conn)
    return render(request, "leases/form.html", status_code, lease=lease, f=f, errors=errors or {},
                  units=units, tenants=tenant_repo.all_for_select(conn),
                  selected={str(t) for t in f.get("tenant_ids", [])})


@router.get("/leases")
def lease_list(request: Request, conn: DB, q: str = "", status: str = "", page: int = 1):
    result = svc.list_leases(conn, status=status or None, q=q or None, page=page)
    return render(request, "leases/list.html", page=result, q=q, status=status, statuses=STATUSES)


@router.get("/leases/new")
def lease_new(request: Request, conn: DB, user: Editor, unit_id: str = "", tenant_id: str = ""):
    f = {"unit_id": unit_id, "tenant_ids": [tenant_id] if tenant_id else [], "start_date": date.today().isoformat(),
         "rent_frequency": "monthly", "rent_due_day": 1}
    if unit_id.isdigit() and (unit := unit_repo.get(conn, int(unit_id))):
        f["rent"] = from_minor(unit["market_rent_minor"]) if unit["market_rent_minor"] else ""
    return _form(request, conn, None, f)


@router.post("/leases/new")
async def lease_create(request: Request, conn: DB, user: Editor):
    f = {}
    try:
        f, data = await _lease_form_data(request)
        lease = svc.create_lease(conn, parse(LeaseIn, data), actor=user)
    except ValidationFailed as exc:
        return _form(request, conn, None, f, exc.field_errors, 422)
    return redirect(f"/leases/{lease['id']}", "Draft lease created. Check the details, then activate it.")


@router.get("/leases/{lease_id}")
def lease_detail(request: Request, lease_id: int, conn: DB):
    lease = svc.get_lease(conn, lease_id)
    return render(request, "leases/detail.html", lease=lease, tenants=lease_repo.tenants(conn, lease_id),
                  statement=svc.statement(conn, lease_id), payments=rent_repo.payments(conn, lease_id),
                  history=audit_repo.for_entity(conn, "lease", lease_id), methods=METHODS,
                  emails=outbox_repo.for_entity(conn, "lease", lease_id),
                  **doc_context(request, conn, "lease", lease_id),
                  today=date.today().isoformat())


@router.get("/leases/{lease_id}/edit")
def lease_edit(request: Request, lease_id: int, conn: DB, user: Editor):
    lease = svc.get_lease(conn, lease_id)
    f = {**lease, "rent": from_minor(lease["rent_minor"]), "deposit": from_minor(lease["deposit_minor"]),
         "tenant_ids": [t["id"] for t in lease_repo.tenants(conn, lease_id)]}
    f["primary_tenant"] = str(f["tenant_ids"][0]) if f["tenant_ids"] else ""
    return _form(request, conn, lease, f)


@router.post("/leases/{lease_id}/edit")
async def lease_update(request: Request, lease_id: int, conn: DB, user: Editor):
    lease = svc.get_lease(conn, lease_id)
    f = {}
    try:
        f, data = await _lease_form_data(request)
        svc.update_lease(conn, lease_id, parse(LeaseIn, data), actor=user)
    except ValidationFailed as exc:
        return _form(request, conn, lease, f, exc.field_errors, 422)
    return redirect(f"/leases/{lease_id}", "Lease updated.")


@router.post("/leases/{lease_id}/activate")
def lease_activate(lease_id: int, conn: DB, user: Editor):
    svc.activate_lease(conn, lease_id, actor=user)
    return redirect(f"/leases/{lease_id}", "Lease activated: unit marked occupied and rent charges generated.")


@router.post("/leases/{lease_id}/end")
async def lease_end(lease_id: int, request: Request, conn: DB, user: Editor):
    f = await form_dict(request)
    try:
        data = parse(LeaseEnd, {"end_date": f.get("end_date"), "terminated": f.get("terminated") == "on"})
        svc.end_lease(conn, lease_id, data, actor=user)
    except AppError as exc:
        detail = next(iter(exc.field_errors.values()), exc.message)
        return redirect(f"/leases/{lease_id}", f"Could not end lease: {detail}")
    return redirect(f"/leases/{lease_id}", "Lease ended: unit is vacant again.")


@router.post("/leases/{lease_id}/payments")
async def lease_payment(lease_id: int, request: Request, conn: DB, user: Editor):
    f = await form_dict(request)
    try:
        amount = to_minor(f.get("amount") or "", allow_zero=False)
    except ValueError as exc:
        return redirect(f"/leases/{lease_id}", f"Payment not recorded: {exc}")
    try:
        data = parse(PaymentIn, {**f, "amount_minor": amount})
        svc.record_payment(conn, lease_id, data, actor=user)
    except AppError as exc:
        detail = next(iter(exc.field_errors.values()), exc.message)
        return redirect(f"/leases/{lease_id}", f"Payment not recorded: {detail}")
    return redirect(f"/leases/{lease_id}", "Payment recorded.")


# ------------------------------------------------------------------ rent / arrears
@router.get("/rent")
def rent_arrears(request: Request, conn: DB):
    rows = svc.arrears(conn)
    total = sum(r["balance_minor"] for r in rows)
    return render(request, "rent/arrears.html", rows=rows, total=total)


@router.post("/rent/generate")
def rent_generate(conn: DB, user: Editor):
    created = svc.generate_rent(conn, actor=user)
    return redirect("/rent", f"{created} new rent charge{'s' if created != 1 else ''} created "
                             "(existing charges are never duplicated).")
