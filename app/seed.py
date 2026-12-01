"""Demo data so there is something realistic to look at while building.

Dates are relative to "today" so the data always looks current.
Money is in minor units: 125000 = 1,250.00.
"""

from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta, timezone


def _d(days_from_today: int) -> str:
    return (date.today() + timedelta(days=days_from_today)).isoformat()


def _ts(days_ago: int) -> str:
    """An ISO UTC timestamp `days_ago` days in the past (same format the database uses)."""
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


PROPERTIES = [
    # name, address_line1, city, postcode, type
    ("Riverside Court", "12 Wharf Road", "Manchester", "M3 4AB", "apartment_block"),
    ("Oak Lane House", "7 Oak Lane", "Leeds", "LS6 2QT", "house"),
    ("Station Lofts", "1 Station Approach", "Bristol", "BS1 6QF", "apartment_block"),
]

UNITS = [
    # property index, label, bedrooms, market rent (minor), status
    (0, "Flat 1", 1, 95000, "occupied"),
    (0, "Flat 2", 2, 125000, "occupied"),
    (0, "Flat 3", 2, 125000, "vacant"),
    (0, "Flat 4", 3, 150000, "occupied"),
    (1, "Whole house", 4, 180000, "occupied"),
    (2, "Loft A", 1, 110000, "occupied"),
    (2, "Loft B", 1, 110000, "unavailable"),
    (2, "Loft C", 2, 140000, "vacant"),
]

TENANTS = [
    # first, last, email, phone, status
    ("Amara", "Okafor", "amara.okafor@example.com", "07700 900101", "active"),
    ("Ben", "Hughes", "ben.hughes@example.com", "07700 900102", "active"),
    ("Chloe", "Hughes", "chloe.hughes@example.com", "07700 900103", "active"),
    ("Dev", "Patel", "dev.patel@example.com", "07700 900104", "active"),
    ("Elena", "Rossi", "elena.rossi@example.com", "07700 900105", "active"),
    ("Femi", "Adeyemi", "femi.adeyemi@example.com", "07700 900106", "active"),
    ("Grace", "Liu", "grace.liu@example.com", "07700 900107", "prospect"),
    ("Harry", "Walsh", None, "07700 900108", "former"),
]

LEASES = [
    # unit index, [tenant indexes] (first = primary), start offset, length days, rent, deposit,
    # (charges left unpaid, extra part-payment on the first unpaid one) — to create realistic arrears
    (0, [0], -300, 365, 95000, 109600, (1, 0)),         # Amara: latest month unpaid
    (1, [1, 2], -120, 365, 125000, 144200, (1, 60000)),  # Hughes: paid 600 of the latest 1,250
    (3, [3], -540, None, 150000, 173000, (3, 0)),       # Dev: three months behind (rolling lease)
    (4, [4], -60, 730, 180000, 207600, (0, 0)),         # Elena: fully paid
    (5, [5], -200, 365, 110000, 126900, (0, 0)),        # Femi: fully paid
]

MAINTENANCE = [
    # unit index, tenant index or None, title, category, priority, status,
    # reported (days ago), resolved (days ago or None), assigned to, cost (minor)
    (0, 0, "Kitchen tap dripping", "plumbing", "low", "open", 3, None, None, None),
    (1, 1, "Boiler not heating water", "heating", "emergency", "in_progress", 2, None, "Ace Heating Ltd", None),
    (3, 3, "Bedroom socket sparking", "electrical", "high", "assigned", 1, None, "Spark Electrical", None),
    (4, 4, "Garden fence panel down", "structural", "medium", "resolved", 20, 15, "Handy Andy", 18500),
    (6, None, "Damp patch after roof leak", "structural", "high", "on_hold", 30, None, "Top Roofing", None),
    (5, 5, "Fridge not cooling", "appliance", "medium", "closed", 45, 41, "Cool Fix", 9000),
    (7, None, "Mice reported in hallway", "pest", "high", "resolved", 60, 55, "PestAway", 12000),
    (2, None, "Smoke alarm check before re-letting", "electrical", "medium", "open", 10, None, None, None),
]


# Demo staff accounts — for local testing only. Change or deactivate them before real use.
DEMO_USERS = [
    # email, full name, role, password
    ("admin@example.com", "Alex Admin", "admin", "admin-demo-pass"),
    ("manager@example.com", "Morgan Manager", "manager", "manager-demo-pass"),
    ("viewer@example.com", "Val Viewer", "viewer", "viewer-demo-pass"),
]


# In demo mode these shared accounts are shown on the login page. Admin is never shared:
# its password comes from HOUSINGCRM_ADMIN_PASSWORD (see config.py).
# M12: one tenant (Amara Okafor) gets a portal login so the portal can be tried straight away.
DEMO_TENANT_LOGIN = ("amara.okafor@example.com", "tenant-demo-pass")

PUBLIC_DEMO_EMAILS = frozenset({"manager@example.com", "viewer@example.com", DEMO_TENANT_LOGIN[0]})


def demo_logins() -> list[dict]:
    """The shared demo accounts, for the login page in demo mode."""
    staff = [{"email": e, "role": r, "password": p} for e, _, r, p in DEMO_USERS if e in PUBLIC_DEMO_EMAILS]
    return staff + [{"email": DEMO_TENANT_LOGIN[0], "role": "tenant (portal)", "password": DEMO_TENANT_LOGIN[1]}]


def seed_users(conn: sqlite3.Connection, admin_password: str | None = None) -> int:
    """Create the demo staff accounts that don't exist yet. Returns how many were created.
    admin_password overrides the published demo password for the admin account."""
    from app.security import hash_password

    created = 0
    with conn:
        for email, name, role, password in DEMO_USERS:
            if conn.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
                continue
            if role == "admin" and admin_password:
                password = admin_password
            conn.execute(
                "INSERT INTO users (email, full_name, role, password_hash) VALUES (?, ?, ?, ?)",
                (email, name, role, hash_password(password)),
            )
            created += 1
    return created


def seed(conn: sqlite3.Connection, admin_password: str | None = None, upload_dir=None) -> bool:
    """Insert demo data. Returns False (and does nothing) if data already exists.
    With upload_dir, sample documents (a lease PDF and a repair photo) are attached too."""
    seed_users(conn, admin_password)
    if conn.execute("SELECT COUNT(*) FROM properties").fetchone()[0]:
        return False

    with conn:  # one transaction: all-or-nothing
        property_ids = [
            conn.execute(
                "INSERT INTO properties (name, address_line1, city, postcode, property_type) "
                "VALUES (?, ?, ?, ?, ?)",
                row,
            ).lastrowid
            for row in PROPERTIES
        ]

        unit_ids = [
            conn.execute(
                "INSERT INTO units (property_id, label, bedrooms, market_rent_minor, status) "
                "VALUES (?, ?, ?, ?, ?)",
                (property_ids[p], label, beds, rent, status),
            ).lastrowid
            for p, label, beds, rent, status in UNITS
        ]

        tenant_ids = [
            conn.execute(
                "INSERT INTO tenants (first_name, last_name, email, phone, status) VALUES (?, ?, ?, ?, ?)",
                row,
            ).lastrowid
            for row in TENANTS
        ]

        lease_plan = []
        for unit, tenants, start, length, rent, deposit, arrears in LEASES:
            end = _d(start + length) if length else None
            due_day = min(date.fromisoformat(_d(start)).day, 28)
            lease_id = conn.execute(
                "INSERT INTO leases (unit_id, start_date, end_date, rent_minor, rent_due_day, deposit_minor, status) "
                "VALUES (?, ?, ?, ?, ?, ?, 'active')",
                (unit_ids[unit], _d(start), end, rent, due_day, deposit),
            ).lastrowid
            lease_plan.append((lease_id, arrears))
            for position, t in enumerate(tenants):
                conn.execute(
                    "INSERT INTO lease_tenants (lease_id, tenant_id, is_primary) VALUES (?, ?, ?)",
                    (lease_id, tenant_ids[t], 1 if position == 0 else 0),
                )

        for unit, tenant, title, category, priority, status, reported, resolved, who, cost in MAINTENANCE:
            conn.execute(
                "INSERT INTO maintenance_requests (unit_id, reported_by_tenant_id, title, category, priority, "
                "status, reported_at, resolved_at, assigned_to, cost_minor) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (unit_ids[unit], tenant_ids[tenant] if tenant is not None else None, title, category, priority,
                 status, _ts(reported), _ts(resolved) if resolved is not None else None, who, cost),
            )

    # M5: charge rent from each lease's start to today, then record payments for most of it.
    from app.services.leases import generate_rent

    generate_rent(conn)
    with conn:
        for lease_id, (unpaid, part) in lease_plan:
            charges = conn.execute("SELECT due_date, amount_minor FROM rent_charges WHERE lease_id = ? "
                                   "ORDER BY due_date", (lease_id,)).fetchall()
            paid = charges[: len(charges) - unpaid] if unpaid else charges
            for i, (due, amount) in enumerate(paid):
                paid_on = min(date.fromisoformat(due) + timedelta(days=i % 3), date.today()).isoformat()
                conn.execute("INSERT INTO payments (lease_id, paid_on, amount_minor, method, reference) "
                             "VALUES (?, ?, ?, 'bank_transfer', ?)", (lease_id, paid_on, amount, f"SO-{lease_id}-{i + 1}"))
            if part and unpaid:
                conn.execute("INSERT INTO payments (lease_id, paid_on, amount_minor, method, reference) "
                             "VALUES (?, ?, ?, 'card', 'part payment')", (lease_id, date.today().isoformat(), part))
    seed_portal(conn)
    if upload_dir is not None:
        seed_documents(conn, upload_dir)
    return True


def seed_portal(conn: sqlite3.Connection) -> None:
    """Amara's portal login, and a work-log note the team has shared with her."""
    from app.security import hash_password

    email, password = DEMO_TENANT_LOGIN
    tenant_id = conn.execute("SELECT id FROM tenants WHERE email = ?", (email,)).fetchone()[0]
    manager = conn.execute("SELECT id FROM users WHERE email = 'manager@example.com'").fetchone()
    tap = conn.execute("SELECT id FROM maintenance_requests WHERE title = 'Kitchen tap dripping'").fetchone()[0]
    with conn:
        conn.execute("INSERT INTO users (email, full_name, role, tenant_id, password_hash) "
                     "VALUES (?, 'Amara Okafor', 'tenant', ?, ?)", (email, tenant_id, hash_password(password)))
        conn.execute("INSERT INTO maintenance_notes (request_id, user_id, body, visible_to_tenant) VALUES (?, ?, ?, 1)",
                     (tap, manager[0] if manager else None,
                      "Thanks for reporting this. A plumber is booked for Thursday morning; "
                      "please make sure someone can let them in."))
        conn.execute("INSERT INTO maintenance_notes (request_id, user_id, body) VALUES (?, ?, ?)",
                     (tap, manager[0] if manager else None, "Internal: washer job, should be under GBP 60."))


def seed_documents(conn: sqlite3.Connection, upload_dir) -> None:
    """Attach generated sample files through the real document service (validation, audit and all)."""
    import io

    from pathlib import Path

    from app.sample_files import sample_pdf, sample_png
    from app.services.documents import save_upload

    lease_id = conn.execute("SELECT lease_id FROM lease_tenants lt JOIN tenants t ON t.id = lt.tenant_id "
                            "WHERE t.email = 'amara.okafor@example.com'").fetchone()[0]
    damp_id = conn.execute("SELECT id FROM maintenance_requests WHERE title LIKE 'Damp patch%'").fetchone()[0]
    pdf = sample_pdf("Assured shorthold tenancy agreement (DEMO)", [
        "Property: Riverside Court, Flat 1, 12 Wharf Road, Manchester M3 4AB",
        "Tenant: Amara Okafor        Rent: GBP 950.00 per month, due monthly",
        "This is a generated sample document for the HousingCRM demo.",
        "It is not a real contract."])
    save_upload(conn, Path(upload_dir), 10, "lease", lease_id, "tenancy-agreement-amara-okafor.pdf", io.BytesIO(pdf))
    save_upload(conn, Path(upload_dir), 10, "maintenance", damp_id, "damp-patch-photo.png", io.BytesIO(sample_png()))
