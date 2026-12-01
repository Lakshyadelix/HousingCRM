"""Property and unit pages."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.deps import DB, Editor
from app.errors import Conflict, ValidationFailed
from app.money import to_minor
from app.repositories import audit as audit_repo
from app.repositories import leases as lease_repo
from app.repositories import maintenance as maintenance_repo
from app.repositories import properties as property_repo
from app.repositories import units as unit_repo
from app.schemas import PropertyIn, UnitIn, parse
from app.services import properties as svc
from app.web import form_dict, int_or_none, redirect, render

router = APIRouter(include_in_schema=False)

PROPERTY_TYPES = ["apartment_block", "house", "hmo", "commercial", "other"]
UNIT_STATUSES = ["vacant", "occupied", "unavailable"]


# --------------------------------------------------------------------- properties
@router.get("/properties")
def property_list(request: Request, conn: DB, q: str = "", page: int = 1):
    return render(request, "properties/list.html", page=svc.list_properties(conn, q=q or None, page=page), q=q)


@router.get("/properties/new")
def property_new(request: Request, user: Editor):
    return render(request, "properties/form.html", prop=None, f={"property_type": "apartment_block"},
                  types=PROPERTY_TYPES)


@router.post("/properties/new")
async def property_create(request: Request, conn: DB, user: Editor):
    f = await form_dict(request)
    try:
        prop = svc.create_property(conn, parse(PropertyIn, f), actor=user)
    except ValidationFailed as exc:
        return render(request, "properties/form.html", 422, prop=None, f=f, errors=exc.field_errors,
                      types=PROPERTY_TYPES)
    return redirect(f"/properties/{prop['id']}", "Property created.")


@router.get("/properties/{property_id}")
def property_detail(request: Request, property_id: int, conn: DB):
    prop = svc.get_property(conn, property_id)
    return render(request, "properties/detail.html", p=prop, units=unit_repo.for_property(conn, property_id),
                  history=audit_repo.for_entity(conn, "property", property_id))


@router.get("/properties/{property_id}/edit")
def property_edit(request: Request, property_id: int, conn: DB, user: Editor):
    prop = svc.get_property(conn, property_id)
    return render(request, "properties/form.html", prop=prop, f=prop, types=PROPERTY_TYPES)


@router.post("/properties/{property_id}/edit")
async def property_update(request: Request, property_id: int, conn: DB, user: Editor):
    prop = svc.get_property(conn, property_id)
    f = await form_dict(request)
    try:
        svc.update_property(conn, property_id, parse(PropertyIn, f), actor=user)
    except ValidationFailed as exc:
        return render(request, "properties/form.html", 422, prop=prop, f=f, errors=exc.field_errors,
                      types=PROPERTY_TYPES)
    return redirect(f"/properties/{property_id}", "Property updated.")


@router.post("/properties/{property_id}/delete")
def property_delete(property_id: int, conn: DB, user: Editor):
    try:
        svc.delete_property(conn, property_id, actor=user)
    except Conflict as exc:
        return redirect(f"/properties/{property_id}", exc.message)
    return redirect("/properties", "Property deleted.")


# -------------------------------------------------------------------------- units
def _unit_form_data(f: dict) -> dict:
    """The form shows rent as '1250.00'; the database wants minor units (125000)."""
    data = dict(f)
    try:
        data["market_rent_minor"] = to_minor(f.get("market_rent") or "0")
    except ValueError as exc:
        raise ValidationFailed("Please fix the highlighted fields.", {"market_rent": str(exc)}) from None
    return data


def _unit_form(request, conn, unit, f, errors=None, status_code=200):
    return render(request, "units/form.html", status_code, unit=unit, f=f, errors=errors or {},
                  properties=property_repo.all_for_select(conn), statuses=UNIT_STATUSES)


@router.get("/units")
def unit_list(request: Request, conn: DB, q: str = "", property_id: str = "", status: str = "", page: int = 1):
    result = svc.list_units(conn, q=q or None, property_id=int_or_none(property_id), status=status or None,
                            page=page)
    return render(request, "units/list.html", page=result, q=q, property_id=property_id, status=status,
                  properties=property_repo.all_for_select(conn), statuses=UNIT_STATUSES)


@router.get("/units/new")
def unit_new(request: Request, conn: DB, user: Editor, property_id: str = ""):
    return _unit_form(request, conn, None, {"property_id": property_id, "bedrooms": 1, "status": "vacant"})


@router.post("/units/new")
async def unit_create(request: Request, conn: DB, user: Editor):
    f = await form_dict(request)
    try:
        unit = svc.create_unit(conn, parse(UnitIn, _unit_form_data(f)), actor=user)
    except ValidationFailed as exc:
        return _unit_form(request, conn, None, f, exc.field_errors, 422)
    return redirect(f"/units/{unit['id']}", "Unit created.")


@router.get("/units/{unit_id}")
def unit_detail(request: Request, unit_id: int, conn: DB):
    return render(request, "units/detail.html", u=svc.get_unit(conn, unit_id),
                  history=audit_repo.for_entity(conn, "unit", unit_id),
                  leases=lease_repo.for_unit(conn, unit_id),
                  maintenance=maintenance_repo.for_unit(conn, unit_id))


@router.get("/units/{unit_id}/edit")
def unit_edit(request: Request, unit_id: int, conn: DB, user: Editor):
    unit = svc.get_unit(conn, unit_id)
    f = dict(unit)
    f["market_rent"] = f"{unit['market_rent_minor'] / 100:.2f}"
    return _unit_form(request, conn, unit, f)


@router.post("/units/{unit_id}/edit")
async def unit_update(request: Request, unit_id: int, conn: DB, user: Editor):
    unit = svc.get_unit(conn, unit_id)
    f = await form_dict(request)
    try:
        svc.update_unit(conn, unit_id, parse(UnitIn, _unit_form_data(f)), actor=user)
    except ValidationFailed as exc:
        return _unit_form(request, conn, unit, f, exc.field_errors, 422)
    return redirect(f"/units/{unit_id}", "Unit updated.")


@router.post("/units/{unit_id}/delete")
def unit_delete(unit_id: int, conn: DB, user: Editor):
    unit = svc.get_unit(conn, unit_id)
    try:
        svc.delete_unit(conn, unit_id, actor=user)
    except Conflict as exc:
        return redirect(f"/units/{unit_id}", exc.message)
    return redirect(f"/properties/{unit['property_id']}", "Unit deleted.")
