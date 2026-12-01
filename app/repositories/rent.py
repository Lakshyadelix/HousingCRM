"""SQL for the rent ledger: charges (money owed) and payments (money received).

The balance is never stored — it is always SUM(charges) - SUM(payments).
"""

from __future__ import annotations

import sqlite3

from app.repositories import base


def add_charge(conn: sqlite3.Connection, lease_id: int, due_date: str, amount_minor: int,
               description: str = "Rent") -> bool:
    """INSERT OR IGNORE + the UNIQUE(lease_id, due_date, description) constraint = idempotent.
    Returns True if a new charge was created, False if it already existed."""
    cur = conn.execute(
        "INSERT OR IGNORE INTO rent_charges (lease_id, due_date, amount_minor, description) VALUES (?, ?, ?, ?)",
        (lease_id, due_date, amount_minor, description),
    )
    return cur.rowcount == 1


def delete_charges_after(conn: sqlite3.Connection, lease_id: int, after_date: str) -> int:
    cur = conn.execute("DELETE FROM rent_charges WHERE lease_id = ? AND due_date > ?", (lease_id, after_date))
    return cur.rowcount


def add_payment(conn: sqlite3.Connection, data: dict) -> int:
    return base.insert(conn, "payments", data)


def payments(conn: sqlite3.Connection, lease_id: int) -> list[dict]:
    return base.fetch_all(conn, """
        SELECT y.*, u.full_name AS recorded_by_name FROM payments y
        LEFT JOIN users u ON u.id = y.recorded_by
        WHERE y.lease_id = ? ORDER BY y.paid_on DESC, y.id DESC""", (lease_id,))


def balance(conn: sqlite3.Connection, lease_id: int) -> int:
    return base.scalar(conn, """
        SELECT COALESCE((SELECT SUM(amount_minor) FROM rent_charges WHERE lease_id = ?), 0)
             - COALESCE((SELECT SUM(amount_minor) FROM payments     WHERE lease_id = ?), 0)""",
                       (lease_id, lease_id))


def statement(conn: sqlite3.Connection, lease_id: int) -> list[dict]:
    """Charges and payments merged in date order, with a running balance.

    UNION ALL stacks the two tables into one list; the window function
    SUM(...) OVER (ORDER BY ...) adds up everything up to and including each row.
    """
    return base.fetch_all(conn, """
        SELECT entry_date, kind, description, debit_minor, credit_minor,
               SUM(debit_minor - credit_minor) OVER (
                   ORDER BY entry_date, sort_order, id ROWS UNBOUNDED PRECEDING) AS balance_minor
        FROM (
            SELECT due_date AS entry_date, 'charge' AS kind, description,
                   amount_minor AS debit_minor, 0 AS credit_minor, 0 AS sort_order, id
            FROM rent_charges WHERE lease_id = :lease
            UNION ALL
            SELECT paid_on, 'payment',
                   'Payment (' || replace(method, '_', ' ') || COALESCE(', ' || reference, '') || ')',
                   0, amount_minor, 1, id
            FROM payments WHERE lease_id = :lease
        )
        ORDER BY entry_date, sort_order, id""", {"lease": lease_id})


# Charges with how much of each is still unpaid. Payments are applied to the OLDEST
# charges first (FIFO): a charge is unpaid by however much the running total of
# charges up to it exceeds everything paid so far.
UNPAID_CHARGES_CTE = """
    paid AS (
        SELECT lease_id, SUM(amount_minor) AS total FROM payments GROUP BY lease_id
    ),
    running AS (
        SELECT c.id, c.lease_id, c.due_date, c.amount_minor,
               SUM(c.amount_minor) OVER (PARTITION BY c.lease_id ORDER BY c.due_date, c.id) AS cumulative
        FROM rent_charges c
    ),
    unpaid AS (
        SELECT r.id, r.lease_id, r.due_date,
               MIN(r.amount_minor, MAX(0, r.cumulative - COALESCE(p.total, 0))) AS unpaid_minor
        FROM running r LEFT JOIN paid p ON p.lease_id = r.lease_id
    )
"""


def arrears(conn: sqlite3.Connection, as_of: str) -> list[dict]:
    """Every lease that owes money, with the oldest unpaid due date and days overdue."""
    return base.fetch_all(conn, f"""
        WITH {UNPAID_CHARGES_CTE}
        SELECT l.id AS lease_id, l.status, u.label AS unit_label, p.name AS property_name,
               (SELECT GROUP_CONCAT(t.first_name || ' ' || t.last_name, ', ')
                  FROM lease_tenants lt JOIN tenants t ON t.id = lt.tenant_id
                 WHERE lt.lease_id = l.id) AS tenant_names,
               SUM(x.unpaid_minor) AS balance_minor,
               MIN(x.due_date) AS oldest_unpaid,
               CAST(julianday(:as_of) - julianday(MIN(x.due_date)) AS INTEGER) AS days_overdue
        FROM unpaid x
        JOIN leases l     ON l.id = x.lease_id
        JOIN units u      ON u.id = l.unit_id
        JOIN properties p ON p.id = u.property_id
        WHERE x.unpaid_minor > 0 AND x.due_date <= :as_of
        GROUP BY l.id
        ORDER BY balance_minor DESC""", {"as_of": as_of})
