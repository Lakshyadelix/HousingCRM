"""Business actions for properties and units."""

from __future__ import annotations

import sqlite3

from app.errors import Conflict, NotFound
from app.repositories import properties as property_repo
from app.repositories import units as unit_repo
from app.schemas import PropertyIn, UnitIn
from app.services.common import integrity_to_error

UNIT_UNIQUE = {"units.property_id, units.label": ("label", "This property already has a unit with that label.")}


# --------------------------------------------------------------------- properties
def list_properties(conn, q=None, page=1):
    return property_repo.search(conn, q=q, page=page)


def get_property(conn: sqlite3.Connection, property_id: int) -> dict:
    prop = property_repo.get(conn, property_id)
    if not prop:
        raise NotFound(f"Property {property_id} not found.")
    return prop


def create_property(conn: sqlite3.Connection, data: PropertyIn, actor=None) -> dict:
    with conn:
        property_id = property_repo.create(conn, data.model_dump(mode="json"))
    return get_property(conn, property_id)


def update_property(conn: sqlite3.Connection, property_id: int, data: PropertyIn, actor=None) -> dict:
    get_property(conn, property_id)
    with conn:
        property_repo.update(conn, property_id, data.model_dump(mode="json"))
    return get_property(conn, property_id)


def delete_property(conn: sqlite3.Connection, property_id: int, actor=None) -> None:
    get_property(conn, property_id)
    try:
        with conn:
            property_repo.delete(conn, property_id)
    except sqlite3.IntegrityError:
        # ON DELETE RESTRICT in the schema is doing its job.
        raise Conflict("This property still has units. Remove or reassign them first.") from None


# -------------------------------------------------------------------------- units
def list_units(conn, q=None, property_id=None, status=None, page=1):
    return unit_repo.search(conn, q=q, property_id=property_id, status=status, page=page)


def get_unit(conn: sqlite3.Connection, unit_id: int) -> dict:
    unit = unit_repo.get(conn, unit_id)
    if not unit:
        raise NotFound(f"Unit {unit_id} not found.")
    return unit


def create_unit(conn: sqlite3.Connection, data: UnitIn, actor=None) -> dict:
    get_property(conn, data.property_id)
    try:
        with conn:
            unit_id = unit_repo.create(conn, data.model_dump(mode="json"))
    except sqlite3.IntegrityError as exc:
        raise integrity_to_error(exc, UNIT_UNIQUE) from None
    return get_unit(conn, unit_id)


def update_unit(conn: sqlite3.Connection, unit_id: int, data: UnitIn, actor=None) -> dict:
    get_unit(conn, unit_id)
    get_property(conn, data.property_id)
    try:
        with conn:
            unit_repo.update(conn, unit_id, data.model_dump(mode="json"))
    except sqlite3.IntegrityError as exc:
        raise integrity_to_error(exc, UNIT_UNIQUE) from None
    return get_unit(conn, unit_id)


def delete_unit(conn: sqlite3.Connection, unit_id: int, actor=None) -> None:
    get_unit(conn, unit_id)
    try:
        with conn:
            unit_repo.delete(conn, unit_id)
    except sqlite3.IntegrityError:
        raise Conflict("This unit has leases or maintenance history, so it can't be deleted. "
                       "Mark it 'unavailable' instead.") from None
