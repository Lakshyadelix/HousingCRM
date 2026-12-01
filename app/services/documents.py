"""Upload, list, download and delete documents.

Safety rules for user-supplied files (the classic upload mistakes, avoided):
1. Never trust the file's name or the browser's Content-Type. We look at the first bytes
   ("magic numbers") to decide what it really is, and only accept PDF, PNG, JPEG, WebP.
2. Never use the user's file name as a path. Files are stored under a random name.
3. Cap the size, and read at most limit+1 bytes, so a huge upload can't fill the disk.
4. When serving a file back, send it with its verified type, `nosniff`, and a CSP sandbox,
   so even a booby-trapped file can't run scripts on our site.
5. Disk + database must agree: write the file first, then the row (if the row fails,
   delete the file). On delete: remove the row first, then the file — a leftover file is
   harmless, a row pointing at a missing file is a broken link.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import secrets
import sqlite3
import unicodedata
from pathlib import Path

from app.config import Settings
from app.errors import NotFound, PermissionDenied, ValidationFailed
from app.repositories import documents as doc_repo
from app.repositories import leases as lease_repo
from app.repositories import maintenance as maintenance_repo
from app.repositories import tenants as tenant_repo
from app.services import audit

log = logging.getLogger("housingcrm")

ENTITY_TYPES = {"tenant": tenant_repo.get, "lease": lease_repo.get_row, "maintenance": maintenance_repo.get_row}
ENTITY_URLS = {"tenant": "/tenants/", "lease": "/leases/", "maintenance": "/maintenance/"}

# (magic bytes at offset 0, content type, extension)
SIGNATURES = [
    (b"%PDF-", "application/pdf", "pdf"),
    (b"\x89PNG\r\n\x1a\n", "image/png", "png"),
    (b"\xff\xd8\xff", "image/jpeg", "jpg"),
]
ALLOWED_DESCRIPTION = "PDF, PNG, JPEG or WebP"


def detect_type(head: bytes) -> tuple[str, str] | None:
    """What the bytes really are, regardless of the file name. None if not allowed."""
    for magic, content_type, ext in SIGNATURES:
        if head.startswith(magic):
            return content_type, ext
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp", "webp"
    return None


def clean_filename(name: str | None) -> str:
    """A display-safe version of the uploaded name: no folders, no control characters."""
    name = (name or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = unicodedata.normalize("NFC", name)
    name = re.sub(r"[\x00-\x1f\x7f\"<>|:*?]", "", name).strip(" .")
    return name[:150] or "document"


def parent_url(entity_type: str, entity_id: int) -> str:
    return f"{ENTITY_URLS.get(entity_type, '/')}{entity_id}"


def _check_parent(conn: sqlite3.Connection, entity_type: str, entity_id: int) -> None:
    getter = ENTITY_TYPES.get(entity_type)
    if not getter or not getter(conn, entity_id):
        raise NotFound("That record doesn't exist.")


def check_can_change(settings: Settings, actor) -> None:
    """In the public demo only the (private) admin may add or remove files, so strangers
    can't use the site to host their own files."""
    if settings.demo_mode and not getattr(actor, "is_admin", False):
        raise PermissionDenied("File uploads are switched off in the public demo.")


def list_for(conn: sqlite3.Connection, entity_type: str, entity_id: int) -> list[dict]:
    return doc_repo.for_entity(conn, entity_type, entity_id)


def save_upload(conn: sqlite3.Connection, upload_dir: Path, max_mb: int, entity_type: str, entity_id: int,
                filename: str | None, stream, actor=None) -> dict:
    """`stream` is any object with .read(n) (FastAPI's UploadFile.file, or an open file)."""
    _check_parent(conn, entity_type, entity_id)
    limit = max_mb * 1024 * 1024
    data = stream.read(limit + 1)
    if not data:
        raise ValidationFailed("Choose a file to upload.", {"file": "Choose a file to upload."})
    if len(data) > limit:
        msg = f"That file is bigger than {max_mb} MB."
        raise ValidationFailed(msg, {"file": msg})
    detected = detect_type(data[:16])
    if not detected:
        msg = f"Only {ALLOWED_DESCRIPTION} files can be uploaded."
        raise ValidationFailed(msg, {"file": msg})
    content_type, ext = detected

    folder = Path(upload_dir)
    folder.mkdir(parents=True, exist_ok=True)
    stored_name = f"{secrets.token_hex(16)}.{ext}"
    final_path = folder / stored_name
    temp_path = folder / f".{stored_name}.part"
    temp_path.write_bytes(data)
    os.replace(temp_path, final_path)  # atomic: the file appears complete or not at all

    original = clean_filename(filename)
    try:
        with conn:
            doc_id = doc_repo.create(conn, {
                "entity_type": entity_type, "entity_id": entity_id, "original_name": original,
                "stored_name": stored_name, "content_type": content_type, "size_bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(), "uploaded_by": actor.id if actor else None})
            audit.record(conn, actor, "document_upload", entity_type, entity_id, {"document": [None, original]})
    except Exception:
        final_path.unlink(missing_ok=True)  # no row -> don't leave an orphan file behind
        raise
    return doc_repo.get(conn, doc_id)


def get_document(conn: sqlite3.Connection, settings: Settings, doc_id: int) -> tuple[dict, Path]:
    doc = doc_repo.get(conn, doc_id)
    if not doc:
        raise NotFound("Document not found.")
    path = settings.upload_dir / doc["stored_name"]
    if not path.is_file():
        log.error("Document %s is missing its file %s", doc_id, path)
        raise NotFound("This document's file is missing. Restore it from a backup.")
    return doc, path


def delete_document(conn: sqlite3.Connection, settings: Settings, doc_id: int, actor=None) -> dict:
    doc = doc_repo.get(conn, doc_id)
    if not doc:
        raise NotFound("Document not found.")
    with conn:
        doc_repo.delete(conn, doc_id)
        audit.record(conn, actor, "document_delete", doc["entity_type"], doc["entity_id"],
                     {"document": [doc["original_name"], None]})
    try:
        (settings.upload_dir / doc["stored_name"]).unlink(missing_ok=True)
    except OSError:
        log.warning("Couldn't delete file for document %s; it is now unused.", doc_id)
    return doc
