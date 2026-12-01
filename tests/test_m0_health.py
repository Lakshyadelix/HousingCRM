"""Milestone 0 — the walking skeleton: server starts, talks to the DB, serves docs."""

from tests.conftest import latest_schema_version
from app import __version__


def test_health_reports_ok_and_schema_version(client):
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["app"] == "HousingCRM"
    assert body["version"] == __version__
    assert body["schema_version"] == latest_schema_version()


def test_home_page_is_html(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "HousingCRM" in response.text


def test_api_docs_are_served(client):
    assert client.get("/docs").status_code == 200
    schema = client.get("/openapi.json").json()
    assert "/health" in schema["paths"]
