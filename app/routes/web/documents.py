"""Document upload / download / delete (staff side)."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse

from app.deps import DB, Editor, User
from app.errors import AppError
from app.services import documents as svc
from app.web import int_or_none, redirect

router = APIRouter(include_in_schema=False)


def file_response(doc: dict, path, download: bool) -> FileResponse:
    """Serve a stored file safely. PDFs always download; images may show inline (for previews)."""
    inline = doc["content_type"].startswith("image/") and not download
    response = FileResponse(path, media_type=doc["content_type"], filename=doc["original_name"],
                            content_disposition_type="inline" if inline else "attachment")
    # Even if a file were booby-trapped, the browser treats it as an isolated, script-less document.
    response.headers["Content-Security-Policy"] = "sandbox; default-src 'none'; img-src 'self'"
    response.headers["Cache-Control"] = "private, max-age=300"
    return response


@router.post("/documents/upload")
async def upload(request: Request, conn: DB, user: Editor):
    form = await request.form()
    entity_type = str(form.get("entity_type", ""))
    entity_id = int_or_none(str(form.get("entity_id", ""))) or 0
    back = svc.parent_url(entity_type, entity_id)
    upload_file = form.get("file")
    is_file = upload_file is not None and not isinstance(upload_file, str)
    try:
        svc.check_can_change(request.app.state.settings, user)
        if not is_file:
            return redirect(back, "Choose a file to upload.")
        settings = request.app.state.settings
        doc = svc.save_upload(conn, settings.upload_dir, settings.max_upload_mb, entity_type, entity_id,
                              upload_file.filename, upload_file.file, actor=user)
    except AppError as exc:
        if exc.status_code in (403, 404):
            raise
        return redirect(back, f"Upload failed: {exc.message}")
    finally:
        if is_file:
            await upload_file.close()
    return redirect(back, f"Uploaded {doc['original_name']}.")


@router.get("/documents/{doc_id}")
def download(request: Request, doc_id: int, conn: DB, user: User, download: int = 0):
    doc, path = svc.get_document(conn, request.app.state.settings, doc_id)
    return file_response(doc, path, bool(download))


@router.post("/documents/{doc_id}/delete")
def delete(request: Request, doc_id: int, conn: DB, user: Editor):
    settings = request.app.state.settings
    svc.check_can_change(settings, user)
    doc = svc.delete_document(conn, settings, doc_id, actor=user)
    return redirect(svc.parent_url(doc["entity_type"], doc["entity_id"]), f"Deleted {doc['original_name']}.")
