"""Data page: CSV export (everyone), CSV import (managers/admins), backup download (admins)."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, Response

from app.backup import backup_database, default_backup_path
from app.deps import DB, Admin, Editor
from app.errors import NotFound
from app.services import audit
from app.services.data_io import EXPORTS, IMPORTERS, export_csv, import_csv, template_csv
from app.web import render

router = APIRouter(include_in_schema=False)

MAX_UPLOAD_BYTES = 2 * 1024 * 1024  # 2 MB is ~20,000 rows: plenty, and stops accidental huge uploads


def _csv_response(text: str, filename: str) -> Response:
    # The BOM (﻿) makes Excel open the file as UTF-8, so names like "Zoë" survive.
    return Response("﻿" + text, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/data")
def data_page(request: Request):
    return render(request, "data.html", exports=list(EXPORTS), importers=list(IMPORTERS), result=None)


@router.get("/export/{kind}.csv")
def export(kind: str, conn: DB):
    if kind not in EXPORTS:
        raise NotFound("Unknown export.")
    return _csv_response(export_csv(conn, kind), f"housingcrm-{kind}-{date.today().isoformat()}.csv")


@router.get("/import/template/{kind}.csv")
def import_template(kind: str):
    if kind not in IMPORTERS:
        raise NotFound("Unknown import type.")
    return _csv_response(template_csv(kind), f"{kind}-template.csv")


@router.post("/import")
async def import_upload(request: Request, conn: DB, user: Editor):
    form = await request.form()
    kind = str(form.get("kind") or "")
    upload = form.get("file")
    error = None
    if kind not in IMPORTERS:
        error = "Choose what you are importing."
    elif upload is None or not hasattr(upload, "read"):
        error = "Choose a CSV file."
    if not error:
        raw = await upload.read(MAX_UPLOAD_BYTES + 1)
        if len(raw) > MAX_UPLOAD_BYTES:
            error = "File is larger than 2 MB. Split it into smaller files."
        else:
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                error = "File isn't UTF-8 text. In Excel use “Save As → CSV UTF-8”."
    if error:
        return render(request, "data.html", 422, exports=list(EXPORTS), importers=list(IMPORTERS),
                      result=None, import_error=error)
    result = import_csv(conn, kind, text, actor=user, dry_run=form.get("dry_run") == "on")
    return render(request, "data.html", exports=list(EXPORTS), importers=list(IMPORTERS), result=result.as_dict())


@router.get("/admin/backup")
def download_backup(request: Request, conn: DB, user: Admin):
    settings = request.app.state.settings
    path = backup_database(settings.db_path, default_backup_path(settings.backup_dir))
    with conn:
        audit.record(conn, user, "backup", "system", None, {"file": [None, path.name]})
    return FileResponse(path, media_type="application/vnd.sqlite3", filename=path.name)
