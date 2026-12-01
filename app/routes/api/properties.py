"""JSON API for properties and units."""

from __future__ import annotations

from fastapi import APIRouter, Query, Response

from app.deps import DB, Editor
from app.routes.api.tenants import page_json
from app.schemas import PropertyIn, UnitIn, UnitStatus
from app.services import properties as svc

router = APIRouter(prefix="/api", tags=["properties & units"])


@router.get("/properties")
def list_properties(conn: DB, q: str | None = None, page: int = Query(1, ge=1)):
    return page_json(svc.list_properties(conn, q=q, page=page))


@router.get("/properties/{property_id}")
def get_property(property_id: int, conn: DB):
    return svc.get_property(conn, property_id)


@router.post("/properties", status_code=201)
def create_property(data: PropertyIn, conn: DB, user: Editor):
    return svc.create_property(conn, data, actor=user)


@router.put("/properties/{property_id}")
def update_property(property_id: int, data: PropertyIn, conn: DB, user: Editor):
    return svc.update_property(conn, property_id, data, actor=user)


@router.delete("/properties/{property_id}", status_code=204)
def delete_property(property_id: int, conn: DB, user: Editor):
    svc.delete_property(conn, property_id, actor=user)
    return Response(status_code=204)


@router.get("/units")
def list_units(
    conn: DB,
    q: str | None = None,
    property_id: int | None = None,
    status: UnitStatus | None = None,
    page: int = Query(1, ge=1),
):
    return page_json(svc.list_units(conn, q=q, property_id=property_id, status=status, page=page))


@router.get("/units/{unit_id}")
def get_unit(unit_id: int, conn: DB):
    return svc.get_unit(conn, unit_id)


@router.post("/units", status_code=201)
def create_unit(data: UnitIn, conn: DB, user: Editor):
    return svc.create_unit(conn, data, actor=user)


@router.put("/units/{unit_id}")
def update_unit(unit_id: int, data: UnitIn, conn: DB, user: Editor):
    return svc.update_unit(conn, unit_id, data, actor=user)


@router.delete("/units/{unit_id}", status_code=204)
def delete_unit(unit_id: int, conn: DB, user: Editor):
    svc.delete_unit(conn, unit_id, actor=user)
    return Response(status_code=204)
