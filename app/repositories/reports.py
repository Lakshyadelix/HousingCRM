"""Reporting SQL: the numbers behind the dashboard.

Every query takes an optional property_id so the whole dashboard can be filtered to one
building. Nothing here is cached or pre-computed: SQLite answers these in milliseconds
at this scale, and computing on read means the dashboard can never disagree with the data.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from app.repositories import base
from app.repositories.maintenance import SLA_HOURS
from app.repositories.rent import UNPAID_CHARGES_CTE


def _prop(alias: str, property_id: int | None) -> tuple[str, dict]:
    """A WHERE fragment restricting `alias`.property_id, or nothing."""
    return (f" AND {alias}.property_id = :property_id", {"property_id": property_id}) if property_id else ("", {})


def occupancy(conn: sqlite3.Connection, property_id: int | None = None) -> dict:
    where, params = _prop("u", property_id)
    row = base.fetch_one(conn, f"""
        SELECT COUNT(*) AS total,
               SUM(status = 'occupied')    AS occupied,
               SUM(status = 'vacant')      AS vacant,
               SUM(status = 'unavailable') AS unavailable
        FROM units u WHERE 1 = 1 {where}""", params)
    row = {k: v or 0 for k, v in row.items()}
    lettable = row["total"] - row["unavailable"]
    row["rate"] = round(100 * row["occupied"] / lettable, 1) if lettable else 0.0
    return row


def rent_roll(conn: sqlite3.Connection, property_id: int | None = None) -> int:
    """Monthly rent due from all active leases (weekly rent converted: x52/12)."""
    where, params = _prop("u", property_id)
    return base.scalar(conn, f"""
        SELECT COALESCE(SUM(CASE l.rent_frequency WHEN 'weekly' THEN l.rent_minor * 52 / 12 ELSE l.rent_minor END), 0)
        FROM leases l JOIN units u ON u.id = l.unit_id
        WHERE l.status = 'active' {where}""", params)


def collection(conn: sqlite3.Connection, as_of: date, days: int = 90, property_id: int | None = None) -> dict:
    """Of the rent that fell due in the last `days` days, how much has been paid?"""
    where, params = _prop("u", property_id)
    params |= {"as_of": as_of.isoformat(), "window": f"-{days} days"}
    due = base.scalar(conn, f"""
        SELECT COALESCE(SUM(c.amount_minor), 0) FROM rent_charges c
        JOIN leases l ON l.id = c.lease_id JOIN units u ON u.id = l.unit_id
        WHERE c.due_date > date(:as_of, :window) AND c.due_date <= :as_of {where}""", params)
    paid = base.scalar(conn, f"""
        SELECT COALESCE(SUM(y.amount_minor), 0) FROM payments y
        JOIN leases l ON l.id = y.lease_id JOIN units u ON u.id = l.unit_id
        WHERE y.paid_on > date(:as_of, :window) AND y.paid_on <= :as_of {where}""", params)
    return {"due_minor": due, "paid_minor": paid, "rate": round(min(100.0, 100 * paid / due), 1) if due else 100.0}


def monthly_rent(conn: sqlite3.Connection, as_of: date, months: int = 12, property_id: int | None = None) -> list[dict]:
    """Charged vs collected per calendar month, oldest first (for the bar chart)."""
    where, params = _prop("u", property_id)
    params |= {"as_of": as_of.isoformat(), "start": f"-{months - 1} months"}
    rows = base.fetch_all(conn, f"""
        WITH RECURSIVE months(m) AS (
            SELECT strftime('%Y-%m', date(:as_of, 'start of month', :start))
            UNION ALL
            SELECT strftime('%Y-%m', date(m || '-01', '+1 month')) FROM months
            WHERE m < strftime('%Y-%m', :as_of)
        )
        SELECT m AS month,
               (SELECT COALESCE(SUM(c.amount_minor), 0) FROM rent_charges c
                  JOIN leases l ON l.id = c.lease_id JOIN units u ON u.id = l.unit_id
                 WHERE substr(c.due_date, 1, 7) = m {where}) AS charged_minor,
               (SELECT COALESCE(SUM(y.amount_minor), 0) FROM payments y
                  JOIN leases l ON l.id = y.lease_id JOIN units u ON u.id = l.unit_id
                 WHERE substr(y.paid_on, 1, 7) = m {where}) AS collected_minor
        FROM months ORDER BY m""", params)
    return rows


def arrears_aging(conn: sqlite3.Connection, as_of: date, property_id: int | None = None) -> dict:
    """Unpaid rent grouped by how late it is — the classic credit-control view."""
    where, params = _prop("u", property_id)
    params |= {"as_of": as_of.isoformat()}
    rows = base.fetch_all(conn, f"""
        WITH {UNPAID_CHARGES_CTE}
        SELECT CASE WHEN julianday(:as_of) - julianday(x.due_date) <= 30 THEN '0–30 days'
                    WHEN julianday(:as_of) - julianday(x.due_date) <= 60 THEN '31–60 days'
                    WHEN julianday(:as_of) - julianday(x.due_date) <= 90 THEN '61–90 days'
                    ELSE '90+ days' END AS bucket,
               SUM(x.unpaid_minor) AS amount_minor
        FROM unpaid x JOIN leases l ON l.id = x.lease_id JOIN units u ON u.id = l.unit_id
        WHERE x.unpaid_minor > 0 AND x.due_date <= :as_of {where}
        GROUP BY bucket""", params)
    buckets = {b: 0 for b in ("0–30 days", "31–60 days", "61–90 days", "90+ days")}
    for row in rows:
        buckets[row["bucket"]] = row["amount_minor"]
    return buckets


def maintenance_summary(conn: sqlite3.Connection, property_id: int | None = None) -> dict:
    where, params = _prop("u", property_id)
    sla_case = "CASE m.priority " + " ".join(f"WHEN '{p}' THEN '+{h} hours'" for p, h in SLA_HOURS.items()) + " END"
    by_status = base.fetch_all(conn, f"""
        SELECT m.status, COUNT(*) AS n FROM maintenance_requests m JOIN units u ON u.id = m.unit_id
        WHERE 1 = 1 {where} GROUP BY m.status""", params)
    by_category = base.fetch_all(conn, f"""
        SELECT m.category, COUNT(*) AS n FROM maintenance_requests m JOIN units u ON u.id = m.unit_id
        WHERE m.reported_at >= date('now', '-12 months') {where} GROUP BY m.category ORDER BY n DESC""", params)
    stats = base.fetch_one(conn, f"""
        SELECT SUM(m.status IN ('open', 'assigned', 'in_progress', 'on_hold')) AS open,
               SUM(m.status IN ('open', 'assigned', 'in_progress', 'on_hold')
                   AND datetime(m.reported_at, {sla_case}) < datetime('now')) AS overdue,
               AVG(CASE WHEN m.resolved_at IS NOT NULL
                        THEN (julianday(m.resolved_at) - julianday(m.reported_at)) * 24 END) AS avg_hours
        FROM maintenance_requests m JOIN units u ON u.id = m.unit_id WHERE 1 = 1 {where}""", params)
    return {
        "by_status": {r["status"]: r["n"] for r in by_status},
        "by_category": {r["category"]: r["n"] for r in by_category},
        "open": stats["open"] or 0,
        "overdue": stats["overdue"] or 0,
        "avg_resolution_hours": round(stats["avg_hours"], 1) if stats["avg_hours"] is not None else None,
    }


def expiring_leases(conn: sqlite3.Connection, as_of: date, days: int = 60, property_id: int | None = None) -> list[dict]:
    where, params = _prop("u", property_id)
    params |= {"as_of": as_of.isoformat(), "window": f"+{days} days"}
    return base.fetch_all(conn, f"""
        SELECT l.id, l.end_date, u.label AS unit_label, p.name AS property_name,
               CAST(julianday(l.end_date) - julianday(:as_of) AS INTEGER) AS days_left,
               (SELECT GROUP_CONCAT(t.first_name || ' ' || t.last_name, ', ')
                  FROM lease_tenants lt JOIN tenants t ON t.id = lt.tenant_id WHERE lt.lease_id = l.id) AS tenant_names
        FROM leases l JOIN units u ON u.id = l.unit_id JOIN properties p ON p.id = u.property_id
        WHERE l.status = 'active' AND l.end_date IS NOT NULL
          AND l.end_date BETWEEN :as_of AND date(:as_of, :window) {where}
        ORDER BY l.end_date""", params)


def arrears_total(conn: sqlite3.Connection, as_of: date, property_id: int | None = None) -> int:
    return sum(arrears_aging(conn, as_of, property_id).values())
