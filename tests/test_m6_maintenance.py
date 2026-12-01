"""Milestone 6 — maintenance: workflow state machine, SLA/overdue, notes, board UI."""

import pytest

from app.db import connect
from app.seed import seed
from app.services import maintenance as svc

PROPERTY = {"name": "Test House", "address_line1": "1 Test St", "city": "Testville", "postcode": "TE1 1ST"}


@pytest.fixture
def unit(client):
    prop = client.post("/api/properties", json=PROPERTY).json()
    return client.post("/api/units", json={"property_id": prop["id"], "label": "Flat 1"}).json()


def _request(client, unit, **extra):
    body = {"unit_id": unit["id"], "title": "Leaking tap", "category": "plumbing", "priority": "high", **extra}
    response = client.post("/api/maintenance", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _move(client, item, status, **extra):
    return client.post(f"/api/maintenance/{item['id']}/status", json={"status": status, **extra})


def _backdate(client, item_id, hours):
    conn = connect(client.app.state.settings.db_path)
    with conn:
        conn.execute("UPDATE maintenance_requests SET reported_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now', ?) "
                     "WHERE id = ?", (f"-{hours} hours", item_id))
    conn.close()


def test_new_request_is_open_with_a_logged_note(client, unit):
    item = _request(client, unit)
    assert item["status"] == "open" and item["overdue"] == 0
    detail = client.get(f"/api/maintenance/{item['id']}").json()
    assert "Request logged" in detail["notes"][0]["body"]


def test_request_with_contractor_starts_assigned(client, unit):
    assert _request(client, unit, assigned_to="Ace Plumbing")["status"] == "assigned"


def test_happy_path_workflow_sets_and_clears_resolved_at(client, unit):
    item = _request(client, unit)
    assert _move(client, item, "assigned", assigned_to="Ace").json()["assigned_to"] == "Ace"
    assert _move(client, item, "in_progress").status_code == 200
    resolved = _move(client, item, "resolved").json()
    assert resolved["resolved_at"]
    reopened = _move(client, item, "in_progress").json()
    assert reopened["resolved_at"] is None
    _move(client, item, "resolved")
    closed = _move(client, item, "closed").json()
    assert closed["status"] == "closed" and closed["next_statuses"] == []


@pytest.mark.parametrize("path", [["closed"], ["resolved", "open"], ["cancelled", "open"]])
def test_illegal_transitions_are_refused(client, unit, path):
    item = _request(client, unit)
    *setup, illegal = path
    for status in setup:
        assert _move(client, item, status).status_code == 200
    response = _move(client, item, illegal)
    assert response.status_code == 409 and "Can't move" in response.json()["detail"]


def test_assigning_requires_a_name(client, unit):
    response = _move(client, _request(client, unit), "assigned")
    assert response.status_code == 422 and "assigned_to" in response.json()["errors"]


def test_overdue_follows_priority_sla(client, unit):
    emergency = _request(client, unit, priority="emergency")
    low = _request(client, unit, priority="low", title="Squeaky door")
    _backdate(client, emergency["id"], 25)   # emergency SLA is 24h -> overdue
    _backdate(client, low["id"], 25)         # low SLA is 336h -> fine
    overdue = client.get("/api/maintenance", params={"overdue": True}).json()["items"]
    assert [i["id"] for i in overdue] == [emergency["id"]]


def test_resolving_late_still_counts_as_breached_but_on_time_does_not(client, unit):
    late = _request(client, unit, priority="emergency")
    on_time = _request(client, unit, priority="emergency", title="Other")
    _backdate(client, late["id"], 30)
    assert _move(client, late, "resolved").json()["overdue"] == 1
    assert _move(client, on_time, "resolved").json()["overdue"] == 0


def test_closed_requests_cannot_be_edited(client, unit):
    item = _request(client, unit)
    _move(client, item, "cancelled")
    body = {"unit_id": unit["id"], "title": "Changed"}
    assert client.put(f"/api/maintenance/{item['id']}", json=body).status_code == 409


def test_status_changes_and_notes_are_audited(client, unit):
    item = _request(client, unit)
    _move(client, item, "in_progress", note="On my way")
    client.post(f"/api/maintenance/{item['id']}/notes", json={"body": "Washer replaced"})
    page = client.get(f"/maintenance/{item['id']}").text
    assert "On my way" in page and "Washer replaced" in page and "Status change" in page


def test_filters(client, unit):
    _request(client, unit, priority="low", category="pest", title="Ants")
    _request(client, unit, priority="high", category="heating", title="No heat")
    items = client.get("/api/maintenance", params={"category": "pest"}).json()["items"]
    assert [i["title"] for i in items] == ["Ants"]
    items = client.get("/api/maintenance", params={"q": "heat"}).json()["items"]
    assert [i["title"] for i in items] == ["No heat"]


def test_board_and_list_views_render(client, unit):
    _request(client, unit, title="Broken window")
    assert "Broken window" in client.get("/maintenance").text
    assert "Broken window" in client.get("/maintenance", params={"view": "list"}).text


def test_web_status_change_and_bad_transition_message(client, unit):
    item = _request(client, unit)
    client.post(f"/maintenance/{item['id']}/status", data={"status": "resolved"})
    response = client.post(f"/maintenance/{item['id']}/status", data={"status": "open"})
    assert "Status not changed" in response.text


def test_web_create_with_cost(client, unit):
    response = client.post("/maintenance/new", data={"unit_id": str(unit["id"]), "title": "Paint hallway",
                                                     "priority": "low", "category": "general", "cost": "250"},
                           follow_redirects=False)
    assert response.status_code == 303
    item = client.get("/api" + response.headers["location"]).json()
    assert item["cost_minor"] == 25000


def test_viewer_is_read_only(client, make_client, unit):
    item = _request(client, unit)
    viewer = make_client("viewer")
    assert viewer.get("/maintenance").status_code == 200
    assert _move(viewer, item, "resolved").status_code == 403


def test_seed_has_overdue_items(db):
    seed(db)
    overdue = svc.list_requests(db, overdue=True).items
    assert {i["title"] for i in overdue} >= {"Boiler not heating water", "Damp patch after roof leak"}
