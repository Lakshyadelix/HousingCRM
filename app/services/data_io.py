"""CSV import and export.

Import rules:
* Every row is validated with the same Pydantic model the forms use, and saved through
  the same service function, so imported records get identical validation and audit rows.
* Good rows are saved; bad rows are reported with their line number and the reason.
  (Each row is its own transaction, so one bad row never blocks the others.)
* `dry_run=True` validates everything and saves nothing: a safe preview.

Export rules:
* Cells that start with = + - @ are prefixed with a quote. Spreadsheet apps treat those as
  formulas, so a tenant named "=HYPERLINK(...)" could otherwise run in Excel ("CSV injection").
"""

from __future__ import annotations

import csv
import io
import sqlite3
from dataclasses import dataclass, field

from app.errors import AppError
from app.repositories import base
from app.schemas import PropertyIn, TenantIn, parse
from app.services import properties as property_svc
from app.services import tenants as tenant_svc

MAX_IMPORT_ROWS = 5000

IMPORTERS = {
    "tenants": {
        "model": TenantIn,
        "save": tenant_svc.create_tenant,
        "columns": ["first_name", "last_name", "email", "phone", "date_of_birth", "emergency_contact", "status", "notes"],
        "required": ["first_name", "last_name"],
        # Checked up front so a dry run reports duplicates too (the database would reject them on save).
        "unique": ("email", "SELECT 1 FROM tenants WHERE email = ? COLLATE NOCASE",
                   "Another tenant already uses this email address."),
    },
    "properties": {
        "model": PropertyIn,
        "save": property_svc.create_property,
        "columns": ["name", "address_line1", "address_line2", "city", "postcode", "property_type", "notes"],
        "required": ["name", "address_line1", "city", "postcode"],
    },
}


@dataclass
class ImportResult:
    kind: str
    dry_run: bool
    created: int = 0
    total: int = 0
    errors: list[dict] = field(default_factory=list)   # [{"line": 3, "errors": {"email": "..."}}]

    def as_dict(self) -> dict:
        return {"kind": self.kind, "dry_run": self.dry_run, "created": self.created, "total": self.total,
                "failed": len(self.errors), "errors": self.errors}


def template_csv(kind: str) -> str:
    """An empty CSV with the right header row, for people to fill in."""
    return ",".join(IMPORTERS[kind]["columns"]) + "\n"


def import_csv(conn: sqlite3.Connection, kind: str, text: str, actor=None, dry_run: bool = False) -> ImportResult:
    spec = IMPORTERS[kind]
    result = ImportResult(kind=kind, dry_run=dry_run)
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))  # strip Excel's byte-order mark
    headers = [h.strip().lower() for h in (reader.fieldnames or [])]
    missing = [c for c in spec["required"] if c not in headers]
    if missing:
        result.errors.append({"line": 1, "errors": {"header": f"Missing column(s): {', '.join(missing)}"}})
        return result
    reader.fieldnames = headers
    seen: set[str] = set()   # unique values earlier in this file

    for line, row in enumerate(reader, start=2):  # line 1 is the header
        if result.total >= MAX_IMPORT_ROWS:
            result.errors.append({"line": line, "errors": {"file": f"Stopped after {MAX_IMPORT_ROWS} rows."}})
            break
        data = {k: (v or "").strip() for k, v in row.items() if k in spec["columns"]}
        if not any(data.values()):
            continue  # skip blank lines
        result.total += 1
        try:
            model = parse(spec["model"], data)
            _check_unique(conn, spec, model, seen)
            if not dry_run:
                spec["save"](conn, model, actor=actor)
            result.created += 1
        except AppError as exc:
            result.errors.append({"line": line, "errors": exc.field_errors or {"row": exc.message}})
    return result


def _check_unique(conn: sqlite3.Connection, spec: dict, model, seen: set[str]) -> None:
    """Reject a value already in the database or earlier in the same file."""
    from app.errors import ValidationFailed

    if "unique" not in spec:
        return
    column, sql, message = spec["unique"]
    value = getattr(model, column)
    if not value:
        return
    key = value.lower()
    if key in seen or base.scalar(conn, sql, (value,)):
        raise ValidationFailed(message, {column: message})
    seen.add(key)


# ------------------------------------------------------------------ export
EXPORTS = {
    "tenants": """SELECT id, first_name, last_name, email, phone, date_of_birth, emergency_contact, status, notes,
                         created_at FROM tenants ORDER BY last_name, first_name""",
    "properties": """SELECT id, name, address_line1, address_line2, city, postcode, property_type, notes
                     FROM properties ORDER BY name""",
    "units": """SELECT u.id, p.name AS property, u.label, u.bedrooms, u.market_rent_minor / 100.0 AS market_rent,
                       u.status FROM units u JOIN properties p ON p.id = u.property_id ORDER BY p.name, u.label""",
    "leases": """SELECT l.id, p.name AS property, u.label AS unit,
                        (SELECT GROUP_CONCAT(t.first_name || ' ' || t.last_name, '; ') FROM lease_tenants lt
                           JOIN tenants t ON t.id = lt.tenant_id WHERE lt.lease_id = l.id) AS tenants,
                        l.start_date, l.end_date, l.rent_minor / 100.0 AS rent, l.rent_frequency, l.rent_due_day,
                        l.deposit_minor / 100.0 AS deposit, l.status,
                        (COALESCE((SELECT SUM(amount_minor) FROM rent_charges c WHERE c.lease_id = l.id), 0)
                         - COALESCE((SELECT SUM(amount_minor) FROM payments y WHERE y.lease_id = l.id), 0)) / 100.0
                          AS balance
                 FROM leases l JOIN units u ON u.id = l.unit_id JOIN properties p ON p.id = u.property_id
                 ORDER BY l.id""",
    "payments": """SELECT y.id, y.lease_id, p.name AS property, u.label AS unit, y.paid_on,
                          y.amount_minor / 100.0 AS amount, y.method, y.reference
                   FROM payments y JOIN leases l ON l.id = y.lease_id JOIN units u ON u.id = l.unit_id
                   JOIN properties p ON p.id = u.property_id ORDER BY y.paid_on, y.id""",
    "maintenance": """SELECT m.id, p.name AS property, u.label AS unit, m.title, m.category, m.priority, m.status,
                             m.assigned_to, m.reported_at, m.resolved_at, m.cost_minor / 100.0 AS cost
                      FROM maintenance_requests m JOIN units u ON u.id = m.unit_id
                      JOIN properties p ON p.id = u.property_id ORDER BY m.reported_at""",
}

_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def _safe(value):
    if isinstance(value, str) and value.startswith(_FORMULA_START):
        return "'" + value
    return value


def export_csv(conn: sqlite3.Connection, kind: str) -> str:
    rows = base.fetch_all(conn, EXPORTS[kind])
    out = io.StringIO()
    columns = list(rows[0]) if rows else [d[0] for d in conn.execute(EXPORTS[kind] + " LIMIT 0").description]
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(columns)
    for row in rows:
        writer.writerow([_safe(row[c]) for c in columns])
    return out.getvalue()
