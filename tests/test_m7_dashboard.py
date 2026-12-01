"""Milestone 7 — reporting dashboard: KPIs, chart data, property filter, expiring leases."""

from datetime import date, timedelta

from app.repositories import reports as repo
from app.seed import seed
from app.services import reports


def _ids(db, sql):
    return [r[0] for r in db.execute(sql)]


def test_occupancy_excludes_unavailable_units(db):
    seed(db)
    o = repo.occupancy(db)
    # demo data: 8 units, 5 occupied, 2 vacant, 1 unavailable -> 5 / 7 lettable
    assert (o["total"], o["occupied"], o["vacant"], o["unavailable"]) == (8, 5, 2, 1)
    assert o["rate"] == round(100 * 5 / 7, 1)


def test_rent_roll_sums_active_leases_and_converts_weekly(db):
    seed(db)
    assert repo.rent_roll(db) == 95000 + 125000 + 150000 + 180000 + 110000
    with db:
        db.execute("UPDATE leases SET rent_frequency = 'weekly', rent_minor = 12000 WHERE id = 1")
    assert repo.rent_roll(db) == 12000 * 52 // 12 + 125000 + 150000 + 180000 + 110000


def test_arrears_total_matches_the_rent_page(db):
    seed(db)
    from app.services.leases import arrears

    assert repo.arrears_total(db, date.today()) == sum(r["balance_minor"] for r in arrears(db))
    aging = repo.arrears_aging(db, date.today())
    assert aging["61–90 days"] > 0 or aging["31–60 days"] > 0  # Dev is ~3 months behind


def test_monthly_series_has_12_months_ending_this_month(db):
    seed(db)
    months = repo.monthly_rent(db, date.today())
    assert len(months) == 12 and months[-1]["month"] == date.today().strftime("%Y-%m")
    assert sum(m["charged_minor"] for m in months) > 0


def test_maintenance_summary(db):
    seed(db)
    mt = repo.maintenance_summary(db)
    assert mt["open"] == 5 and mt["overdue"] >= 2
    assert mt["avg_resolution_hours"] and mt["avg_resolution_hours"] > 24
    assert mt["by_status"]["resolved"] == 2


def test_property_filter_narrows_everything(db):
    seed(db)
    oak = _ids(db, "SELECT id FROM properties WHERE name = 'Oak Lane House'")[0]
    s = reports.summary(db, property_id=oak)
    assert s["occupancy"]["total"] == 1 and s["rent_roll_minor"] == 180000
    assert s["arrears_minor"] == 0


def test_expiring_leases_window(db):
    seed(db)
    soon = (date.today() + timedelta(days=20)).isoformat()
    with db:
        db.execute("UPDATE leases SET end_date = ? WHERE id = 2", (soon,))
    rows = repo.expiring_leases(db, date.today())
    assert [r["id"] for r in rows] == [2] and rows[0]["days_left"] == 20


def test_dashboard_page_and_api(client):
    page = client.get("/dashboard")
    assert page.status_code == 200 and "Occupancy" in page.text and "dashboard-data" in page.text
    api = client.get("/api/reports/summary").json()
    assert {"occupancy", "rent_roll_minor", "arrears_aging", "monthly_rent", "maintenance"} <= set(api)


def test_home_redirects_to_dashboard(client):
    response = client.get("/", follow_redirects=False)
    assert response.headers["location"] == "/dashboard"


def test_viewers_can_see_the_dashboard(make_client):
    assert make_client("viewer").get("/dashboard").status_code == 200
