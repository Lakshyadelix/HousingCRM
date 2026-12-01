"""Assembles the dashboard: one call, one dict, used by both the HTML page and the JSON API."""

from __future__ import annotations

import sqlite3
from datetime import date

from app.repositories import reports as repo


def summary(conn: sqlite3.Connection, property_id: int | None = None, as_of: date | None = None) -> dict:
    as_of = as_of or date.today()
    return {
        "as_of": as_of.isoformat(),
        "property_id": property_id,
        "occupancy": repo.occupancy(conn, property_id),
        "rent_roll_minor": repo.rent_roll(conn, property_id),
        "arrears_minor": repo.arrears_total(conn, as_of, property_id),
        "collection_90d": repo.collection(conn, as_of, 90, property_id),
        "monthly_rent": repo.monthly_rent(conn, as_of, 12, property_id),
        "arrears_aging": repo.arrears_aging(conn, as_of, property_id),
        "maintenance": repo.maintenance_summary(conn, property_id),
        "expiring_leases": repo.expiring_leases(conn, as_of, 60, property_id),
    }
