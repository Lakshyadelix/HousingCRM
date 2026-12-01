"""Milestone 8 — CSV import/export, backup/restore, logging and the 500 page."""

from tests.conftest import latest_schema_version
import csv
import io
import sqlite3

import pytest
from fastapi.testclient import TestClient

from app import cli
from app.backup import BackupError, backup_database, restore_database, verify_backup
from app.seed import seed
from app.services.data_io import export_csv, import_csv

GOOD_AND_BAD = (
    "first_name,last_name,email,phone,status\n"
    "Zoë,Quinn,zoe@example.com,07700 900200,prospect\n"
    ",NoFirstName,nf@example.com,,prospect\n"           # line 3: first_name missing
    "Yusuf,Ali,not-an-email,,active\n"                  # line 4: bad email
    "\n"                                                 # blank lines are skipped
    "Xia,Wong,,,former\n"
)


# ------------------------------------------------------------------ import
def test_import_saves_good_rows_and_reports_bad_ones(db):
    result = import_csv(db, "tenants", GOOD_AND_BAD)
    assert (result.created, result.total) == (2, 4)
    assert [e["line"] for e in result.errors] == [3, 4]
    assert "first_name" in result.errors[0]["errors"] and "email" in result.errors[1]["errors"]
    names = {r[0] for r in db.execute("SELECT first_name FROM tenants")}
    assert names == {"Zoë", "Xia"}


def test_dry_run_saves_nothing(db):
    result = import_csv(db, "tenants", GOOD_AND_BAD, dry_run=True)
    assert result.created == 2 and db.execute("SELECT COUNT(*) FROM tenants").fetchone()[0] == 0


def test_import_rejects_missing_columns_and_duplicate_emails(db):
    assert import_csv(db, "tenants", "first_name\nA\n").errors[0]["line"] == 1
    import_csv(db, "tenants", "first_name,last_name,email\nA,B,dup@example.com\n")
    again = import_csv(db, "tenants", "first_name,last_name,email\nC,D,dup@example.com\n")
    assert again.created == 0 and "email" in again.errors[0]["errors"]


def test_imported_rows_are_audited(db):
    import_csv(db, "properties", "name,address_line1,city,postcode\nNew Block,1 High St,York,YO1 1AA\n")
    assert db.execute("SELECT COUNT(*) FROM audit_log WHERE entity_type = 'property' AND action = 'create'"
                      ).fetchone()[0] == 1


def test_web_import_upload(client):
    response = client.post("/import", data={"kind": "tenants"},
                           files={"file": ("t.csv", GOOD_AND_BAD.encode("utf-8-sig"), "text/csv")})
    assert response.status_code == 200
    assert "2</strong> of 4" in response.text and "Line" in response.text
    assert client.get("/api/tenants", params={"q": "Quinn"}).json()["total"] == 1


def test_viewer_cannot_import(make_client):
    viewer = make_client("viewer")
    response = viewer.post("/import", data={"kind": "tenants"}, files={"file": ("t.csv", b"x", "text/csv")})
    assert response.status_code == 403


# ------------------------------------------------------------------ export
def test_export_round_trips_and_neutralises_formulas(db):
    import_csv(db, "tenants", "first_name,last_name,notes\n=HYPERLINK(\"x\"),Evil,+cmd\nAnn,Lee,\n")
    rows = list(csv.DictReader(io.StringIO(export_csv(db, "tenants"))))
    evil = next(r for r in rows if r["last_name"] == "Evil")
    assert evil["first_name"].startswith("'=") and evil["notes"] == "'+cmd"


@pytest.mark.parametrize("kind", ["tenants", "properties", "units", "leases", "payments", "maintenance"])
def test_every_export_downloads(client, kind):
    response = client.get(f"/export/{kind}.csv")
    assert response.status_code == 200 and response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]


def test_lease_export_shows_balance_in_pounds(db):
    seed(db)
    rows = list(csv.DictReader(io.StringIO(export_csv(db, "leases"))))
    dev = next(r for r in rows if r["tenants"] == "Dev Patel")
    assert float(dev["balance"]) == 4500.0


# ------------------------------------------------------------------ backup / restore
def test_backup_restore_round_trip(db, db_path, tmp_path):
    seed(db)
    before = db.execute("SELECT COUNT(*) FROM payments").fetchone()[0]
    backup = backup_database(db_path, tmp_path / "b.db")
    assert verify_backup(backup) == latest_schema_version()

    with db:
        db.execute("DELETE FROM payments")  # disaster strikes
    db.close()

    version, safety = restore_database(backup, db_path, tmp_path / "backups")
    assert version == latest_schema_version() and safety and safety.exists()
    conn = sqlite3.connect(db_path)
    assert conn.execute("SELECT COUNT(*) FROM payments").fetchone()[0] == before
    conn.close()


def test_restore_refuses_a_non_crm_file(tmp_path, db_path):
    junk = tmp_path / "junk.db"
    junk.write_bytes(b"this is not a database at all" * 10)
    with pytest.raises(BackupError):
        restore_database(junk, db_path, tmp_path)
    empty = tmp_path / "empty.db"
    sqlite3.connect(empty).close()
    with pytest.raises(BackupError):
        verify_backup(empty)


def test_cli_backup_and_restore(monkeypatch, tmp_path, capsys):
    db_file = tmp_path / "cli.db"
    monkeypatch.setenv("HOUSINGCRM_DB_PATH", str(db_file))
    monkeypatch.setenv("HOUSINGCRM_SECRET_KEY", "x")
    assert cli.main(["reset", "--yes"]) == 0
    assert cli.main(["backup", "--to", str(tmp_path / "snap.db")]) == 0
    assert cli.main(["restore", str(tmp_path / "snap.db")]) == 1          # needs --yes
    assert cli.main(["restore", str(tmp_path / "snap.db"), "--yes"]) == 0
    assert "Restored" in capsys.readouterr().out


def test_admin_backup_download_is_admin_only(client, make_client):
    response = client.get("/admin/backup")
    assert response.status_code == 200 and response.content[:15] == b"SQLite format 3"
    assert make_client("manager").get("/admin/backup").status_code == 403


# ------------------------------------------------------------------ errors & logging
def test_unexpected_errors_get_a_friendly_page_with_reference(app, client, caplog):
    @app.get("/boom")
    def boom():
        raise RuntimeError("kaboom")

    cookies = dict(client.cookies)
    safe = TestClient(app, raise_server_exceptions=False, cookies=cookies)
    response = safe.get("/boom")
    assert response.status_code == 500 and "reference" in response.text and "kaboom" not in response.text
    assert any("kaboom" in (r.exc_text or "") or "Unhandled error" in r.message for r in caplog.records)


def test_requests_are_logged(client, caplog):
    caplog.set_level("INFO", logger="housingcrm")
    client.get("/dashboard")
    assert any("GET /dashboard -> 200" in r.getMessage() for r in caplog.records)


def test_dry_run_catches_duplicate_emails_and_bad_dates(db):
    import_csv(db, "tenants", "first_name,last_name,email\nAnn,Lee,ann@example.com\n")
    text = ("first_name,last_name,email,date_of_birth\n"
            "Bob,Ray,ANN@example.com,\n"         # line 2: already in the database (case-insensitive)
            "Cat,Fox,cat@example.com,\n"
            "Dan,Fox,cat@example.com,\n"          # line 4: repeats line 3
            "Eve,Moss,,31/01/1990\n")             # line 5: wrong date format
    result = import_csv(db, "tenants", text, dry_run=True)
    assert result.created == 1 and [e["line"] for e in result.errors] == [2, 4, 5]
    assert "YYYY-MM-DD" in result.errors[2]["errors"]["date_of_birth"]
