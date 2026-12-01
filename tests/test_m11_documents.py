"""Milestone 11 — document uploads (and the classic upload attacks they must resist)."""

import io

import pytest
from fastapi.testclient import TestClient

from app import cli
from app.config import Settings
from app.errors import ValidationFailed
from app.main import create_app
from app.sample_files import sample_pdf, sample_png
from app.seed import DEMO_USERS, seed
from app.services import documents as svc

PDF = sample_pdf("Test", ["hello"])
PNG = sample_png(40, 30)


@pytest.fixture
def lease_id(client):
    """A lease to attach files to (created through the API)."""
    pid = client.post("/api/properties", json={"name": "P", "address_line1": "1 St", "city": "York",
                                               "postcode": "YO1 1AA"}).json()["id"]
    uid = client.post("/api/units", json={"property_id": pid, "label": "Flat 1"}).json()["id"]
    tid = client.post("/api/tenants", json={"first_name": "Tia", "last_name": "Ng"}).json()["id"]
    return client.post("/api/leases", json={"unit_id": uid, "tenant_ids": [tid], "start_date": "2026-01-01",
                                            "rent_minor": 90000}).json()["id"]


def upload(client, name, data, entity_type="lease", entity_id=1):
    return client.post("/documents/upload", data={"entity_type": entity_type, "entity_id": str(entity_id)},
                       files={"file": (name, data, "application/octet-stream")}, follow_redirects=False)


def docs(db):
    return [dict(r) for r in db.execute("SELECT * FROM documents ORDER BY id")]


# ------------------------------------------------------------------ pure helpers
def test_file_type_comes_from_the_bytes_not_the_name():
    assert svc.detect_type(PDF[:16]) == ("application/pdf", "pdf")
    assert svc.detect_type(PNG[:16]) == ("image/png", "png")
    assert svc.detect_type(b"\xff\xd8\xff\xe0rest") == ("image/jpeg", "jpg")
    assert svc.detect_type(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == ("image/webp", "webp")
    assert svc.detect_type(b"<html><script>") is None
    assert svc.detect_type(b"MZ\x90\x00") is None          # a Windows .exe


def test_uploaded_names_are_cleaned():
    assert svc.clean_filename("../../app/main.py") == "main.py"
    assert svc.clean_filename("C:\\Users\\me\\lease.pdf") == "lease.pdf"
    assert svc.clean_filename('bad"<name>\x00.pdf') == "badname.pdf"
    assert svc.clean_filename("") == "document"


# ------------------------------------------------------------------ upload
def test_upload_stores_under_a_random_name_and_audits(client, db, db_path, lease_id):
    response = upload(client, "../../Tenancy agreement.pdf", PDF, entity_id=lease_id)
    assert response.status_code == 303 and response.headers["location"] == f"/leases/{lease_id}"
    [doc] = docs(db)
    assert doc["original_name"] == "Tenancy agreement.pdf" and doc["content_type"] == "application/pdf"
    assert doc["stored_name"].endswith(".pdf") and "Tenancy" not in doc["stored_name"]
    assert (db_path.parent / "uploads" / doc["stored_name"]).read_bytes() == PDF
    assert len(doc["sha256"]) == 64 and doc["size_bytes"] == len(PDF)
    page = client.get(f"/leases/{lease_id}").text
    assert "Tenancy agreement.pdf" in page and "Document upload" in page   # Documents panel + History


def test_disguised_and_empty_files_are_rejected(client, db, lease_id):
    response = upload(client, "invoice.pdf", b"<html><script>alert(1)</script>", entity_id=lease_id)
    assert response.status_code == 303 and "Only+PDF" in response.headers.get("set-cookie", "").replace("%20", "+")
    upload(client, "empty.pdf", b"", entity_id=lease_id)
    assert docs(db) == []


def test_size_limit_reads_no_more_than_limit_plus_one(db, tmp_path, lease_id):
    class CountingStream(io.BytesIO):
        asked = 0

        def read(self, n=-1):
            CountingStream.asked = n
            return super().read(n)

    with pytest.raises(ValidationFailed, match="bigger than 1 MB"):
        svc.save_upload(db, tmp_path / "up", 1, "lease", lease_id, "big.pdf", CountingStream(b"%PDF-" + b"0" * 2_000_000))
    assert CountingStream.asked == 1024 * 1024 + 1
    assert not (tmp_path / "up").exists() or not any((tmp_path / "up").iterdir())


def test_unknown_record_is_404(client):
    assert upload(client, "a.pdf", PDF, entity_type="lease", entity_id=999).status_code == 404
    assert upload(client, "a.pdf", PDF, entity_type="users", entity_id=1).status_code == 404


# ------------------------------------------------------------------ download
def test_images_show_inline_pdfs_download_both_sandboxed(client, db, lease_id):
    upload(client, "photo.png", PNG, entity_id=lease_id)
    upload(client, "lease.pdf", PDF, entity_id=lease_id)
    png_id, pdf_id = (d["id"] for d in docs(db))
    image = client.get(f"/documents/{png_id}")
    assert image.status_code == 200 and image.content == PNG and image.headers["content-type"] == "image/png"
    assert image.headers["content-disposition"].startswith("inline")
    assert image.headers["content-security-policy"].startswith("sandbox")
    assert image.headers["x-content-type-options"] == "nosniff"
    pdf = client.get(f"/documents/{pdf_id}")
    assert pdf.headers["content-disposition"].startswith("attachment") and pdf.content == PDF


def test_permissions(client, make_client, anon, db, lease_id):
    upload(client, "lease.pdf", PDF, entity_id=lease_id)
    doc_id = docs(db)[0]["id"]
    viewer = make_client("viewer")
    assert viewer.get(f"/documents/{doc_id}").status_code == 200                 # staff can read
    assert upload(viewer, "x.pdf", PDF, entity_id=lease_id).status_code == 403    # but not upload
    assert viewer.post(f"/documents/{doc_id}/delete").status_code == 403
    assert anon.get(f"/documents/{doc_id}", follow_redirects=False).status_code == 303   # -> login
    assert upload(make_client("manager"), "m.pdf", PDF, entity_id=lease_id).status_code == 303


def test_delete_removes_row_then_file_and_audits(client, db, db_path, lease_id):
    upload(client, "lease.pdf", PDF, entity_id=lease_id)
    doc = docs(db)[0]
    assert client.post(f"/documents/{doc['id']}/delete", follow_redirects=False).status_code == 303
    assert docs(db) == [] and not (db_path.parent / "uploads" / doc["stored_name"]).exists()
    assert db.execute("SELECT COUNT(*) FROM audit_log WHERE action = 'document_delete'").fetchone()[0] == 1
    assert client.get(f"/documents/{doc['id']}").status_code == 404


# ------------------------------------------------------------------ demo mode, seed, backup
def test_demo_mode_only_admin_can_upload(tmp_path):
    passwords = {e: p for e, _, _, p in DEMO_USERS}
    app = create_app(Settings(db_path=tmp_path / "demo.db", secret_key="s" * 40, demo_mode=True,
                              admin_password="private-admin-pass"))
    with TestClient(app) as c:
        lease = c.app.state  # noqa: F841 - just to show the app started
        c.post("/login", data={"email": "manager@example.com", "password": passwords["manager@example.com"]})
        assert upload(c, "x.pdf", PDF, entity_id=1).status_code == 403
        page = c.get("/leases/1").text
        assert "Uploading is switched off in the public demo" in page and "tenancy-agreement" in page


def test_seed_attaches_valid_sample_documents(db, tmp_path):
    seed(db, upload_dir=tmp_path / "uploads")
    rows = docs(db)
    assert {r["entity_type"] for r in rows} == {"lease", "maintenance"}
    for r in rows:
        data = (tmp_path / "uploads" / r["stored_name"]).read_bytes()
        assert svc.detect_type(data[:16])[0] == r["content_type"]
    assert data.endswith(b"IEND\xaeB`\x82") or data.rstrip().endswith(b"%%EOF")


def test_cli_backup_and_restore_include_uploaded_files(monkeypatch, tmp_path):
    monkeypatch.setenv("HOUSINGCRM_DB_PATH", str(tmp_path / "cli.db"))
    assert cli.main(["reset", "--yes"]) == 0
    uploads = tmp_path / "uploads"
    before = sorted(p.name for p in uploads.iterdir())
    assert len(before) == 2
    assert cli.main(["backup", "--to", str(tmp_path / "snap.db")]) == 0
    assert (tmp_path / "snap-files").is_dir()
    for p in uploads.iterdir():
        p.unlink()                                   # disaster: files lost
    assert cli.main(["restore", str(tmp_path / "snap.db"), "--yes"]) == 0
    assert sorted(p.name for p in uploads.iterdir()) == before
