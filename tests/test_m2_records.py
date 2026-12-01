"""Milestone 2 — properties, units & tenants: CRUD, validation, search, pagination, UI."""

import pytest

from app.money import format_money, from_minor, to_minor

TENANT = {"first_name": "Ada", "last_name": "Lovelace", "email": "ada@example.com", "phone": "07700 900999"}
PROPERTY = {"name": "Test House", "address_line1": "1 Test St", "city": "Testville", "postcode": "TE1 1ST"}


# ------------------------------------------------------------------ money helpers
@pytest.mark.parametrize("text,expected", [("1250", 125000), ("1,250.50", 125050), ("£99.999", 10000), ("0", 0)])
def test_to_minor(text, expected):
    assert to_minor(text) == expected


@pytest.mark.parametrize("bad", ["", "abc", "-5", "NaN"])
def test_to_minor_rejects_bad_input(bad):
    with pytest.raises(ValueError):
        to_minor(bad)


def test_money_formatting():
    assert format_money(125050, "GBP") == "£1,250.50"
    assert format_money(-500, "USD") == "-$5.00"
    assert from_minor(125050) == "1250.50"


# -------------------------------------------------------------------- tenants API
def test_tenant_crud_round_trip(client):
    created = client.post("/api/tenants", json=TENANT)
    assert created.status_code == 201
    tenant = created.json()
    assert tenant["status"] == "prospect" and tenant["id"]

    fetched = client.get(f"/api/tenants/{tenant['id']}").json()
    assert fetched["email"] == "ada@example.com"

    updated = client.put(f"/api/tenants/{tenant['id']}", json={**TENANT, "phone": "0123 456789", "status": "active"})
    assert updated.status_code == 200
    assert updated.json()["phone"] == "0123 456789"

    archived = client.post(f"/api/tenants/{tenant['id']}/archive").json()
    assert archived["status"] == "former"


@pytest.mark.parametrize("bad", [
    {"last_name": "NoFirst"},
    {**TENANT, "email": "not-an-email"},
    {**TENANT, "status": "vip"},
    {**TENANT, "phone": "call me"},
])
def test_tenant_validation_rejects_bad_input(client, bad):
    assert client.post("/api/tenants", json=bad).status_code == 422


def test_duplicate_tenant_email_is_a_friendly_error(client):
    client.post("/api/tenants", json=TENANT)
    response = client.post("/api/tenants", json={**TENANT, "first_name": "Other"})
    assert response.status_code == 422
    assert "email" in response.json()["errors"]


def test_missing_tenant_is_404(client):
    assert client.get("/api/tenants/9999").status_code == 404


def test_tenant_search_and_pagination(client):
    for i in range(25):
        client.post("/api/tenants", json={"first_name": f"Person{i:02d}", "last_name": "Smith"})
    client.post("/api/tenants", json=TENANT)

    page1 = client.get("/api/tenants", params={"per_page": 10}).json()
    assert page1["total"] == 26 and page1["pages"] == 3 and len(page1["items"]) == 10

    found = client.get("/api/tenants", params={"q": "lovelace"}).json()
    assert [t["email"] for t in found["items"]] == ["ada@example.com"]

    by_email = client.get("/api/tenants", params={"q": "ada@"}).json()
    assert by_email["total"] == 1


def test_search_treats_wildcards_literally(client):
    client.post("/api/tenants", json=TENANT)
    assert client.get("/api/tenants", params={"q": "%"}).json()["total"] == 0


# ----------------------------------------------------------- properties & units API
def test_property_and_unit_crud(client):
    prop = client.post("/api/properties", json=PROPERTY).json()
    unit = client.post("/api/units", json={"property_id": prop["id"], "label": "Flat 1",
                                           "market_rent_minor": 100000}).json()
    assert unit["property_name"] == "Test House"

    listed = client.get("/api/properties").json()["items"][0]
    assert listed["unit_count"] == 1 and listed["occupied_count"] == 0

    dup = client.post("/api/units", json={"property_id": prop["id"], "label": "Flat 1"})
    assert dup.status_code == 422 and "label" in dup.json()["errors"]


def test_cannot_delete_property_with_units(client):
    prop = client.post("/api/properties", json=PROPERTY).json()
    client.post("/api/units", json={"property_id": prop["id"], "label": "Flat 1"})
    response = client.delete(f"/api/properties/{prop['id']}")
    assert response.status_code == 409


def test_unit_needs_existing_property(client):
    assert client.post("/api/units", json={"property_id": 999, "label": "X"}).status_code == 404


def test_bad_postcode_rejected(client):
    assert client.post("/api/properties", json={**PROPERTY, "postcode": "!!"}).status_code == 422


# ------------------------------------------------------------------------ web UI
def test_tenant_web_flow(client):
    page = client.get("/tenants")
    assert page.status_code == 200 and "Tenants" in page.text

    created = client.post("/tenants/new", data=TENANT, follow_redirects=False)
    assert created.status_code == 303
    detail = client.get(created.headers["location"])
    assert "Ada Lovelace" in detail.text and "Tenant created." in detail.text

    tenant_id = created.headers["location"].rsplit("/", 1)[1]
    client.post(f"/tenants/{tenant_id}/edit", data={**TENANT, "phone": "0999 111222"})
    assert "0999 111222" in client.get(f"/tenants/{tenant_id}").text

    assert "Lovelace" in client.get("/tenants", params={"q": "Ada"}).text


def test_web_form_shows_validation_errors(client):
    response = client.post("/tenants/new", data={"first_name": "", "last_name": "X", "email": "bad"})
    assert response.status_code == 422
    assert "This field is required." in response.text
    assert "Enter a valid email address" in response.text


def test_unit_form_converts_rent_to_minor_units(client):
    prop = client.post("/api/properties", json=PROPERTY).json()
    response = client.post("/units/new", data={"property_id": prop["id"], "label": "Flat 9",
                                               "bedrooms": "2", "market_rent": "1,250.50", "status": "vacant"},
                           follow_redirects=False)
    assert response.status_code == 303
    unit_id = response.headers["location"].rsplit("/", 1)[1]
    assert client.get(f"/api/units/{unit_id}").json()["market_rent_minor"] == 125050


def test_web_404_page(client):
    response = client.get("/tenants/9999")
    assert response.status_code == 404 and "not found" in response.text.lower()


def test_properties_and_units_pages_render(client):
    prop = client.post("/api/properties", json=PROPERTY).json()
    client.post("/api/units", json={"property_id": prop["id"], "label": "Flat 1"})
    for url in ("/properties", f"/properties/{prop['id']}", "/units", "/units/new", "/properties/new"):
        assert client.get(url).status_code == 200, url
