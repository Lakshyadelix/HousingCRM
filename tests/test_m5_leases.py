"""Milestone 5 — leases & rent: lifecycle, idempotent charge generation, ledger, arrears."""

from datetime import date, timedelta

import pytest

from app.db import connect
from app.seed import seed
from app.services import leases as svc
from app.services.leases import due_dates

PROPERTY = {"name": "Test House", "address_line1": "1 Test St", "city": "Testville", "postcode": "TE1 1ST"}


def _setup(client, tenants=1):
    prop = client.post("/api/properties", json=PROPERTY).json()
    unit = client.post("/api/units", json={"property_id": prop["id"], "label": "Flat 1"}).json()
    tenant_ids = [client.post("/api/tenants", json={"first_name": f"T{i}", "last_name": "Test"}).json()["id"]
                  for i in range(tenants)]
    return unit, tenant_ids


def _lease(client, unit_id, tenant_ids, start, **extra):
    body = {"unit_id": unit_id, "tenant_ids": tenant_ids, "start_date": start, "rent_minor": 100000,
            "rent_due_day": 1, **extra}
    response = client.post("/api/leases", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _months_ago(n: int) -> str:
    d = date.today().replace(day=1)
    for _ in range(n):
        d = (d - timedelta(days=1)).replace(day=1)
    return d.isoformat()


# ------------------------------------------------------------------ pure date logic
def test_monthly_due_dates():
    got = due_dates(date(2026, 1, 15), None, date(2026, 4, 20), "monthly", 15)
    assert got == [date(2026, 1, 15), date(2026, 2, 15), date(2026, 3, 15), date(2026, 4, 15)]


def test_monthly_due_day_before_start_skips_first_month():
    got = due_dates(date(2026, 1, 20), None, date(2026, 3, 31), "monthly", 1)
    assert got == [date(2026, 2, 1), date(2026, 3, 1)]


def test_weekly_due_dates_and_end_date_cutoff():
    assert len(due_dates(date(2026, 1, 1), None, date(2026, 1, 29), "weekly", 1)) == 5
    got = due_dates(date(2026, 1, 1), date(2026, 2, 10), date(2026, 6, 1), "monthly", 1)
    assert got == [date(2026, 1, 1), date(2026, 2, 1)]


# ------------------------------------------------------------------ lifecycle
def test_new_lease_is_draft_with_no_charges(client):
    unit, tenants = _setup(client)
    lease = _lease(client, unit["id"], tenants, _months_ago(2))
    assert lease["status"] == "draft" and lease["balance_minor"] == 0


def test_activation_charges_rent_and_updates_unit_and_tenants(client):
    unit, tenants = _setup(client, tenants=2)
    lease = _lease(client, unit["id"], tenants, _months_ago(2))
    active = client.post(f"/api/leases/{lease['id']}/activate").json()
    assert active["status"] == "active"
    assert active["balance_minor"] == 3 * 100000  # 2 months ago, last month, this month
    assert client.get(f"/api/units/{unit['id']}").json()["status"] == "occupied"
    assert all(client.get(f"/api/tenants/{t}").json()["status"] == "active" for t in tenants)


def test_generating_rent_twice_never_double_charges(client):
    unit, tenants = _setup(client)
    lease = _lease(client, unit["id"], tenants, _months_ago(3))
    client.post(f"/api/leases/{lease['id']}/activate")
    assert client.post("/api/rent/generate").json()["created"] == 0
    assert client.get(f"/api/leases/{lease['id']}").json()["balance_minor"] == 4 * 100000


def test_second_active_lease_on_same_unit_is_blocked(client):
    unit, tenants = _setup(client)
    first = _lease(client, unit["id"], tenants, _months_ago(1))
    client.post(f"/api/leases/{first['id']}/activate")
    second = _lease(client, unit["id"], tenants, _months_ago(0))
    response = client.post(f"/api/leases/{second['id']}/activate")
    assert response.status_code == 409 and "already has an active lease" in response.json()["detail"]


def test_active_lease_cannot_be_edited(client):
    unit, tenants = _setup(client)
    lease = _lease(client, unit["id"], tenants, _months_ago(0))
    client.post(f"/api/leases/{lease['id']}/activate")
    body = {"unit_id": unit["id"], "tenant_ids": tenants, "start_date": _months_ago(0), "rent_minor": 1}
    assert client.put(f"/api/leases/{lease['id']}", json=body).status_code == 409


def test_ending_a_lease_frees_unit_and_marks_tenants_former(client):
    unit, tenants = _setup(client)
    lease = _lease(client, unit["id"], tenants, _months_ago(2))
    client.post(f"/api/leases/{lease['id']}/activate")
    ended = client.post(f"/api/leases/{lease['id']}/end",
                        json={"end_date": _months_ago(1), "terminated": True}).json()
    assert ended["status"] == "terminated"
    assert ended["balance_minor"] == 2 * 100000  # this month's charge (after the end date) was removed
    assert client.get(f"/api/units/{unit['id']}").json()["status"] == "vacant"
    assert client.get(f"/api/tenants/{tenants[0]}").json()["status"] == "former"


def test_tenant_on_active_lease_cannot_be_archived(client):
    unit, tenants = _setup(client)
    lease = _lease(client, unit["id"], tenants, _months_ago(0))
    client.post(f"/api/leases/{lease['id']}/activate")
    assert client.post(f"/api/tenants/{tenants[0]}/archive").status_code == 409


def test_lease_validation(client):
    unit, tenants = _setup(client)
    bad = client.post("/api/leases", json={"unit_id": unit["id"], "tenant_ids": [], "start_date": "2026-05-01",
                                           "end_date": "2026-01-01", "rent_minor": 0})
    assert bad.status_code == 422
    assert {"tenant_ids", "rent_minor"} <= set(bad.json()["errors"])


# ------------------------------------------------------------------ ledger
def test_payments_reduce_balance_and_statement_runs(client):
    unit, tenants = _setup(client)
    lease = _lease(client, unit["id"], tenants, _months_ago(1))
    client.post(f"/api/leases/{lease['id']}/activate")  # 2 charges = 2,000.00
    paid = client.post(f"/api/leases/{lease['id']}/payments",
                       json={"paid_on": date.today().isoformat(), "amount_minor": 150000})
    assert paid.status_code == 201 and paid.json()["balance_minor"] == 50000
    statement = client.get(f"/api/leases/{lease['id']}/statement").json()
    assert [e["balance_minor"] for e in statement["entries"]][-1] == 50000
    assert [e["kind"] for e in statement["entries"]].count("charge") == 2


def test_payment_on_draft_lease_is_blocked(client):
    unit, tenants = _setup(client)
    lease = _lease(client, unit["id"], tenants, _months_ago(0))
    response = client.post(f"/api/leases/{lease['id']}/payments",
                           json={"paid_on": date.today().isoformat(), "amount_minor": 100})
    assert response.status_code == 409


def test_arrears_uses_oldest_charge_first(client):
    unit, tenants = _setup(client)
    start = _months_ago(2)
    lease = _lease(client, unit["id"], tenants, start)
    client.post(f"/api/leases/{lease['id']}/activate")  # 3 charges
    client.post(f"/api/leases/{lease['id']}/payments",
                json={"paid_on": date.today().isoformat(), "amount_minor": 150000})  # covers 1.5 charges
    arrears = client.get("/api/rent/arrears").json()
    assert arrears["total_minor"] == 150000
    row = arrears["leases"][0]
    assert row["oldest_unpaid"] == _months_ago(1)  # the first charge is fully paid
    assert row["days_overdue"] == (date.today() - date.fromisoformat(_months_ago(1))).days


def test_seed_creates_realistic_arrears(db):
    seed(db)
    rows = svc.arrears(db)
    names = {r["tenant_names"] for r in rows}
    assert "Dev Patel" in names and "Amara Okafor" in names and "Elena Rossi" not in names
    dev = next(r for r in rows if r["tenant_names"] == "Dev Patel")
    assert dev["balance_minor"] == 3 * 150000


# ------------------------------------------------------------------ permissions & web
def test_viewer_cannot_change_leases(client, make_client):
    unit, tenants = _setup(client)
    viewer = make_client("viewer")
    body = {"unit_id": unit["id"], "tenant_ids": tenants, "start_date": "2026-01-01", "rent_minor": 100}
    assert viewer.post("/api/leases", json=body).status_code == 403
    assert viewer.post("/api/rent/generate").status_code == 403
    assert viewer.get("/leases").status_code == 200


def test_web_lease_flow(client):
    unit, tenants = _setup(client, tenants=2)
    form = {"unit_id": str(unit["id"]), "tenant_ids": [str(t) for t in tenants], "primary_tenant": str(tenants[1]),
            "start_date": _months_ago(1), "rent": "1,000.00", "deposit": "1200", "rent_frequency": "monthly",
            "rent_due_day": "1"}
    created = client.post("/leases/new", data=form, follow_redirects=False)
    assert created.status_code == 303
    url = created.headers["location"]
    lease_id = int(url.rsplit("/", 1)[1])
    conn = connect(client.app.state.settings.db_path)
    try:
        primary = conn.execute("SELECT tenant_id FROM lease_tenants WHERE lease_id = ? AND is_primary = 1",
                               (lease_id,)).fetchone()[0]
    finally:
        conn.close()
    assert primary == tenants[1]

    client.post(f"{url}/activate")
    client.post(f"{url}/payments", data={"paid_on": date.today().isoformat(), "amount": "500", "method": "cash"})
    page = client.get(url).text
    assert "Rent statement" in page and "£1,500.00" in page and "Payment (cash" in page
    assert "Lease activated" not in client.get("/rent").text  # flash shown once only
    assert "T0 Test" in client.get("/rent").text


def test_web_lease_form_errors_rerender(client):
    unit, _ = _setup(client)
    response = client.post("/leases/new", data={"unit_id": str(unit["id"]), "start_date": "2026-01-01",
                                                 "rent": "abc"})
    assert response.status_code == 422 and "Enter an amount" in response.text
